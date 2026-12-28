"""Tests for core/llm_client.py — retry semantics and SSE parsing (S2-B5/B6)."""
from __future__ import annotations

import io
import threading
import time
import urllib.error

import pytest

import core.llm_client as llm


def _http_error(code, headers=None):
    return urllib.error.HTTPError("https://x/y", code, "boom", headers or {}, None)


class TestRetrySemantics:

    def test_429_honors_retry_after_and_closes_response(self, monkeypatch):
        sleeps, closed, calls = [], [], []
        monkeypatch.setattr(llm.time, "sleep", lambda s: sleeps.append(s))

        def fake_urlopen(req, timeout=None):
            calls.append(1)
            err = _http_error(429, {"Retry-After": "7"})
            err.close = lambda: closed.append(429)
            raise err

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        try:
            llm._urlopen_with_retry(object(), timeout=5)
            raise AssertionError("should have raised")
        except urllib.error.HTTPError as e:
            assert e.code == 429
        assert len(calls) == llm._MAX_RETRIES + 1
        assert closed == [429, 429]      # socket closed before each retry
        assert sleeps == [7, 7]          # Retry-After beats backoff

    def test_500_without_header_uses_backoff(self, monkeypatch):
        sleeps, calls = [], []
        monkeypatch.setattr(llm.time, "sleep", lambda s: sleeps.append(s))

        def fake_urlopen(req, timeout=None):
            calls.append(1)
            raise _http_error(500)

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        try:
            llm._urlopen_with_retry(object(), timeout=5)
            raise AssertionError("should have raised")
        except urllib.error.HTTPError:
            pass
        assert sleeps == [2.0, 4.0]

    def test_retry_after_capped_at_max_sleep(self, monkeypatch):
        sleeps = []
        monkeypatch.setattr(llm.time, "sleep", lambda s: sleeps.append(s))
        monkeypatch.setattr(
            "urllib.request.urlopen",
            lambda req, timeout=None: (_ for _ in ()).throw(
                _http_error(429, {"Retry-After": "120"})
            ),
        )
        try:
            llm._urlopen_with_retry(object(), timeout=5)
            raise AssertionError("should have raised")
        except urllib.error.HTTPError:
            pass
        assert sleeps == [llm._RETRY_MAX_SLEEP, llm._RETRY_MAX_SLEEP]

    def test_404_raises_immediately_no_retry(self, monkeypatch):
        calls = []
        monkeypatch.setattr(llm.time, "sleep", lambda s: None)

        def fake_urlopen(req, timeout=None):
            calls.append(1)
            raise _http_error(404)

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        try:
            llm._urlopen_with_retry(object(), timeout=5)
            raise AssertionError("should have raised")
        except urllib.error.HTTPError as e:
            assert e.code == 404
        assert len(calls) == 1  # non-retryable: never retried

    def test_transient_then_success(self, monkeypatch):
        monkeypatch.setattr(llm.time, "sleep", lambda s: None)
        marker = object()
        attempts = []

        def fake_urlopen(req, timeout=None):
            attempts.append(1)
            if len(attempts) < 2:
                raise _http_error(503)
            return marker

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        assert llm._urlopen_with_retry(object(), timeout=5) is marker
        assert len(attempts) == 2


class TestSseParsing:

    def _collect(self, lines, monkeypatch, cancel_event=None):
        body = b"\n".join(lines) + b"\n"
        monkeypatch.setattr(llm, "_make_request", lambda payload: object())
        monkeypatch.setattr(
            llm, "_open_cancellable",
            lambda request, deadline, cancel_event: io.BytesIO(body),
        )
        return list(llm.call_llm_streaming(
            [{"role": "user", "content": "x"}],
            cancel_event=cancel_event if cancel_event is not None else threading.Event(),
        ))

    def test_no_space_data_and_no_space_done(self, monkeypatch):
        out = self._collect([b'data:{"a": 1}', b'', b'data:[DONE]'], monkeypatch)
        assert out == [{"a": 1}]

    def test_disconnected_stream_does_not_authorize_a_tool_or_summary(self, monkeypatch):
        with pytest.raises(ConnectionError, match="before completion"):
            self._collect([b'data: {"choices":[{"delta":{"content":"done"}}]}'], monkeypatch)
        with pytest.raises(ConnectionError, match="Invalid data"):
            self._collect([b'data: {"choices":', b'data: [DONE]'], monkeypatch)

    def test_final_reason_without_done_sentinel_is_complete(self, monkeypatch):
        chunks = self._collect([b'data: {"choices":[{"finish_reason":"stop"}]}'], monkeypatch)
        assert chunks == [{"choices": [{"finish_reason": "stop"}]}]

    def test_spaced_forms_still_work(self, monkeypatch):
        out = self._collect(
            [b'data: {"a": 1}', b'data: {"b": 2}', b'data: [DONE]'], monkeypatch
        )
        assert out == [{"a": 1}, {"b": 2}]

    def test_non_data_lines_skipped(self, monkeypatch):
        out = self._collect(
            [b'event: message', b': keepalive', b'data:{"ok": true}', b'data: [DONE]'],
            monkeypatch,
        )
        assert out == [{"ok": True}]


class _SliceResponse:
    """Returns scripted lines, then sets the cancel flag."""

    def __init__(self, lines, cancel_after, flag):
        self._lines = list(lines)
        self._reads = 0
        self._cancel_after = cancel_after
        self._flag = flag
        self.closed = False

    def readline(self):
        self._reads += 1
        if not self._lines:
            return b""
        line = self._lines.pop(0)
        if self._reads >= self._cancel_after:
            self._flag.set()
        return line

    def close(self):
        self.closed = True


class TestCancelSlices:

    def test_cancel_before_open_does_not_call_network(self, monkeypatch):
        called = []
        monkeypatch.setattr(llm, "_make_request", lambda payload: object())
        monkeypatch.setattr(
            llm, "_open_cancellable",
            lambda *args: called.append(1),
        )
        flag = threading.Event()
        flag.set()
        try:
            list(llm.call_llm_streaming(
                [{"role": "user", "content": "x"}], cancel_event=flag,
            ))
            raise AssertionError("should have cancelled")
        except llm.LlmCancelled:
            pass
        assert called == []

    def test_timeout_slice_keeps_partial_then_cancel(self, monkeypatch):
        flag = threading.Event()
        body = [
            b'data: {"choices":[{"delta":{"content":"partial"}}]}',
            b"data: [DONE]",
        ]
        resp = _SliceResponse(body, cancel_after=1, flag=flag)
        monkeypatch.setattr(llm, "_make_request", lambda payload: object())
        monkeypatch.setattr(
            llm, "_open_cancellable",
            lambda request, deadline, cancel_event: resp,
        )
        seen = []
        try:
            for chunk in llm.call_llm_streaming(
                [{"role": "user", "content": "x"}], cancel_event=flag,
            ):
                seen.append(chunk)
            raise AssertionError("should have cancelled")
        except llm.LlmCancelled:
            pass
        assert seen == [{"choices": [{"delta": {"content": "partial"}}]}]
        assert resp.closed
        payload = llm.interrupted_result("partial")
        assert payload["interrupted"] is True
        assert payload["choices"][0]["message"]["content"] == "partial"
        assert payload["choices"][0]["finish_reason"] == "interrupted"

    def test_open_stops_during_retry_sleep(self, monkeypatch):
        flag = threading.Event()
        monkeypatch.setattr(llm.time, "sleep", lambda _s: flag.set())
        monkeypatch.setattr(
            "urllib.request.urlopen",
            lambda req, timeout=None: (_ for _ in ()).throw(
                urllib.error.URLError("refused")
            ),
        )
        try:
            llm._open_cancellable(object(), time.monotonic() + 30, flag)
            raise AssertionError("should have cancelled")
        except llm.LlmCancelled:
            pass

    def test_open_timeout_is_the_remaining_deadline(self, monkeypatch):
        """A one-second urlopen timeout drops the request before the first byte."""
        seen = []

        def fake_urlopen(req, timeout=None):
            seen.append(timeout)
            return io.BytesIO(b"")

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        llm._open_cancellable(object(), time.monotonic() + 30, threading.Event())
        assert len(seen) == 1
        assert seen[0] > 5

    def test_open_cancel_stops_within_a_slice(self, monkeypatch):
        """Stop during a slow first byte must land in ~one second, not at
        the full deadline (S11-R2)."""
        flag = threading.Event()
        release = threading.Event()

        def fake_urlopen(req, timeout=None):
            release.wait(10)  # blocks like a reasoning model thinking
            return io.BytesIO(b"")

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)

        def set_cancel():
            time.sleep(0.2)
            flag.set()

        threading.Thread(target=set_cancel, daemon=True).start()
        started = time.monotonic()
        try:
            llm._open_cancellable(object(), time.monotonic() + 30, flag)
            raise AssertionError("should have cancelled")
        except llm.LlmCancelled:
            pass
        assert time.monotonic() - started < 5
        release.set()

    def test_natural_eof_wins_over_cancel(self):
        """A stream that ends while Stop is pressed stays a complete
        response, not a cancellation (S11-R2)."""
        flag = threading.Event()

        class _EofCancelResponse:
            def __init__(self):
                self._reads = 0

            def readline(self):
                self._reads += 1
                if self._reads == 1:
                    return b'data: {"choices":[{"delta":{"content":"done"}}]}\n'
                # Cancel fires on the EOF read itself, after a beat so the
                # consumer's post-yield check has already passed.
                time.sleep(0.05)
                flag.set()
                return b""

            def close(self):
                pass

        resp = _EofCancelResponse()
        lines = list(llm._iter_lines(resp, time.monotonic() + 5, flag))
        assert len(lines) == 1

    def test_stream_options_dropped_on_400(self, monkeypatch):
        """Providers rejecting stream_options with HTTP 400 get exactly one
        retry without it, so usage calibration never breaks the call."""
        payloads = []
        monkeypatch.setattr(
            llm, "_make_request",
            # copy: the 400-fallback mutates the live payload dict
            lambda payload: payloads.append(dict(payload)) or object(),
        )
        calls = []

        def fake_urlopen(req, timeout=None):
            calls.append(1)
            if len(calls) == 1:
                raise _http_error(400)
            return io.BytesIO(b"data: [DONE]\n\n")

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        out = list(llm.call_llm_streaming([{"role": "user", "content": "x"}]))
        assert out == []
        assert len(payloads) == 2
        assert "stream_options" in payloads[0]
        assert "stream_options" not in payloads[1]

    def test_iter_lines_deadline_exceeded_raises_timeout(self):
        """S11-R5: a deadline already in the past closes and raises — it
        used to be reachable only through the timeout slice."""
        class _Resp:
            reads = 0
            closed = False

            def readline(self):
                self.reads += 1
                return b"data: {}\n"

            def close(self):
                self.closed = True

        resp = _Resp()
        with pytest.raises(TimeoutError):
            list(llm._iter_lines(resp, time.monotonic() - 1, threading.Event()))
        assert resp.closed
        assert resp.reads == 0

    @pytest.mark.parametrize("ending", ["cancel", "timeout", "done", "caller_close"])
    def test_stream_does_not_wait_for_a_locked_response_close(self, monkeypatch, ending):
        """Simulate BufferedReader.close waiting on a stalled read, even after
        socket shutdown. Exercise the public generator's cleanup as well."""
        waiting = threading.Event()
        release = threading.Event()
        closed = threading.Event()
        flag = threading.Event()
        pending = [b'data: {"a": 1}\n']
        if ending == "done":
            pending.append(b"data: [DONE]\n")

        class _PausedResponse:
            closes = 0

            def readline(self):
                if pending:
                    return pending.pop(0)
                waiting.set()
                release.wait(3)
                return b""

            def close(self):
                self.closes += 1
                release.wait(3)
                closed.set()

        resp = _PausedResponse()
        monkeypatch.setattr(llm, "_make_request", lambda payload: object())
        monkeypatch.setattr(llm, "_open_cancellable", lambda *_: resp)
        if ending == "timeout":
            monkeypatch.setattr(llm._config, "LLM_TIMEOUT", 0.3)
        stream = llm.call_llm_streaming([], cancel_event=flag)
        try:
            assert next(stream) == {"a": 1}
            assert waiting.wait(1)
            started = time.monotonic()
            if ending == "cancel":
                flag.set()
                with pytest.raises(llm.LlmCancelled):
                    next(stream)
            elif ending == "timeout":
                with pytest.raises(TimeoutError):
                    next(stream)
            elif ending == "done":
                assert list(stream) == []
            else:
                stream.close()
            assert time.monotonic() - started < 1.5
        finally:
            release.set()
        assert closed.wait(1)
        assert resp.closes == 1

    def test_iter_lines_reader_exception_is_reraised(self):
        """S11-R5: a server-side disconnect (reader thread exception) must
        surface as the original error, not silently end the stream."""
        class _Resp:
            def readline(self):
                raise OSError("connection reset by peer")

            def close(self):
                pass

        resp = _Resp()
        try:
            list(llm._iter_lines(resp, time.monotonic() + 10, threading.Event()))
            raise AssertionError("should have re-raised")
        except OSError:
            pass

    def test_slow_first_byte_is_a_single_request(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Handler(BaseHTTPRequestHandler):
            hits = 0

            def do_POST(self):
                type(self).hits += 1
                time.sleep(1.5)
                body = b"data: [DONE]\n\n"
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, fmt, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/chat/completions",
                data=b"{}",
                headers={"Content-Type": "application/json"},
            )
            started = time.monotonic()
            resp = llm._open_cancellable(
                req, started + 8, threading.Event(),
            )
            elapsed = time.monotonic() - started
            assert elapsed >= 1.4
            assert Handler.hits == 1
            assert resp.status == 200
            assert llm._response_socket(resp) is not None
            resp.close()
        finally:
            server.shutdown()
            server.server_close()

    def test_pause_between_chunks_stays_readable(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                first = b'data: {"choices":[{"delta":{"content":"A"}}]}\n\n'
                second = (
                    b'data: {"choices":[{"delta":{"content":"B"}}]}\n\n'
                    b"data: [DONE]\n\n"
                )
                self.wfile.write(b"%x\r\n%s\r\n" % (len(first), first))
                self.wfile.flush()
                time.sleep(1.5)
                self.wfile.write(b"%x\r\n%s\r\n" % (len(second), second))
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()

            def log_message(self, fmt, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/chat/completions",
                data=b"{}",
                headers={"Content-Type": "application/json"},
            )
            started = time.monotonic()
            resp = urllib.request.urlopen(req, timeout=8)
            lines = [
                line.decode()
                for line in llm._iter_lines(resp, started + 8, threading.Event())
            ]
            resp.close()
            assert any('"A"' in line for line in lines)
            assert any('"B"' in line for line in lines)
            assert time.monotonic() - started >= 1.4
        finally:
            server.shutdown()
            server.server_close()

    def test_cancel_during_pause(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Transfer-Encoding", "chunked")
                self.end_headers()
                first = b'data: {"choices":[{"delta":{"content":"A"}}]}\n\n'
                self.wfile.write(b"%x\r\n%s\r\n" % (len(first), first))
                self.wfile.flush()
                time.sleep(8)
                self.wfile.write(b"0\r\n\r\n")
                self.wfile.flush()

            def log_message(self, fmt, *args):
                return

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        port = server.server_address[1]
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        flag = threading.Event()

        def cancel_soon():
            time.sleep(0.3)
            flag.set()

        threading.Thread(target=cancel_soon, daemon=True).start()
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/v1/chat/completions",
                data=b"{}",
                headers={"Content-Type": "application/json"},
            )
            started = time.monotonic()
            resp = urllib.request.urlopen(req, timeout=12)
            try:
                list(llm._iter_lines(resp, started + 12, flag))
                raise AssertionError("should have cancelled")
            except llm.LlmCancelled:
                pass
            finally:
                resp.close()
            assert time.monotonic() - started < 2.5
        finally:
            server.shutdown()
            server.server_close()
