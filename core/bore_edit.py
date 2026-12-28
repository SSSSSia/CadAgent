"""Recognise a complete, protected single-dimension edit, never fragments."""
from __future__ import annotations

import re

from core.explicit_dimensions import measurements

# The suffix may only restate geometry protected by the material comparison.
# Keep extra instructions, counts, selectors and unrecognised conditions for
# the regular grounding path. A named bore is resolved against the live shape.
_KEEP = (
    r"孔径|孔深|孔位|孔距|孔数|直径|深度|位置|方向|外径|长度|宽度|高度|厚度|"
    r"主体|实体|外形|轮廓|圆柱体?|长方体|其[余他它](?:部分|尺寸|特征)?"
)
_EDIT = re.compile(
    r"\s*(?:请\s*)?(?P<only>只|仅|仅仅)?(?:把|将)?\s*"
    r"(?P<source>(?P<hole>盲孔|贯穿孔|通孔|孔)(?:的)?\s*(?P<field>深度?|直径|径)"
    r"\s*(?:改为|改成|调整为|改到|调到|设为)\s*[0-9]+(?:\.[0-9]+)?\s*(?:毫米|厘米|mm|cm)?)"
    rf"(?:\s*[,，]\s*(?P<keep>(?:{_KEEP})(?:\s*(?:、|及|和|与)\s*(?:{_KEEP}))*)"
    r"(?:都|均)?(?:保持)?不变)?\s*[。.]?\s*", re.I,
)


def single_bore_edit(text):
    match = _EDIT.fullmatch(text)
    if not match or not (match["only"] or match["keep"]):
        return None
    field = "depth" if "深" in match["field"] else "diameter"
    keep = match["keep"] or ""
    if ("深" if field == "depth" else "径") in keep.replace("外径", ""):
        return None
    source = match["source"].strip()
    numbers = measurements(source)
    if len(numbers) != 1 or not 0 < numbers[0][2] < 1e15:
        return None
    spec = {"kind": "bore_group", "source": source, field: numbers[0][2]}
    if match["hole"] != "孔":
        spec["through"] = match["hole"] != "盲孔"
        if field == "depth" and spec["through"]:
            return None
    return spec
