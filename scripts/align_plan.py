"""Fit a 2D similarity between a plan and a metric ground plane. Pure Python 3.9+."""
import argparse
import json
import math
from pathlib import Path
import sys


def validate(rows):
    if not isinstance(rows, list):
        raise ValueError("expected a list of anchor pairs")
    for pair in rows:
        if (not isinstance(pair, list) or len(pair) != 2 or
                any(not isinstance(v, list) or len(v) != 2 for v in pair) or
                any(type(x) not in (int, float) or not math.isfinite(x) for v in pair for x in v)):
            raise ValueError("each pair must be [[u,v],[x,y]] with finite numeric values")
    return [(complex(*p), complex(*q)) for p,q in rows]


def solve(data, image_y_down=False):
    if not isinstance(data, dict) or set(data)-{"fit", "check"}:
        raise ValueError("expected an object with fit and optional check")
    anchors = validate(data.get("fit"))
    check = validate(data.get("check", []))
    if len(anchors) < 2:
        raise ValueError("at least two corresponding points required")
    if len({p for p,_ in anchors}) < len(anchors) or len({q for _,q in anchors}) < len(anchors):
        raise ValueError("duplicate fit point")
    if any(p in {s for s,_ in anchors} or q in {t for _,t in anchors} for p,q in check):
        raise ValueError("check points must be independent of fit points")

    def orient(p):
        return p.conjugate() if image_y_down else p

    n = len(anchors)
    source = sum((orient(p) for p,_ in anchors), 0j)/n
    target = sum((q for _,q in anchors), 0j)/n
    spread = sum(abs(orient(p)-source)**2 for p,_ in anchors)
    if not spread or not math.isfinite(spread):
        raise ValueError("invalid spread of fit points")
    factor = sum((orient(p)-source).conjugate()*(q-target) for p,q in anchors)/spread
    offset = target-factor*source
    if not (0 < abs(factor) < math.inf and abs(offset) < math.inf):
        raise ValueError("no usable uniform scale")
    def residuals(pairs):
        errors = []
        for p,q in pairs:
            t = factor*orient(p)+offset
            # Displacement from the transformed reference to the observed target.
            errors.append(dict(mapped=[t.real,t.imag], observed=[q.real,q.imag],
                               dx=q.real-t.real, dy=q.imag-t.imag, distance=abs(t-q)))
        return errors

    turn = -1 if image_y_down else 1
    fit_errors, check_errors = residuals(anchors), residuals(check)
    return dict(scale=abs(factor), rotationDegrees=math.degrees(math.atan2(factor.imag,factor.real)),
                imageYDown=image_y_down, matrix=[[factor.real,-turn*factor.imag,offset.real],
                                                [factor.imag,turn*factor.real,offset.imag]],
                fit=fit_errors, check=check_errors,
                rmsFit=math.sqrt(sum(e["distance"]**2 for e in fit_errors)/n),
                maxCheck=max((e["distance"] for e in check_errors),default=None))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("anchors", type=Path)
    cli.add_argument("--image-y-down", action="store_true", help="invert the source vertical axis before rotation")
    cli.add_argument("--max-error", type=float, help="exit 2 if a held-out residual exceeds this target-unit tolerance")
    args = cli.parse_args()
    if args.max_error is not None and not (0 <= args.max_error < math.inf):
        cli.error("expected a finite non-negative tolerance")
    try:
        result = solve(json.loads(args.anchors.read_text(encoding="utf-8-sig")), args.image_y_down)
        if args.max_error is not None and result["maxCheck"] is None:
            raise ValueError("tolerance requires at least one independent check point")
        print(json.dumps(result, indent=2, allow_nan=False))
    except (OSError, ValueError, OverflowError) as error:
        print(type(error).__name__ if isinstance(error, OSError) else str(error), file=sys.stderr)
        return 1
    return 2 if args.max_error is not None and result["maxCheck"] > args.max_error else 0


if __name__ == "__main__":
    raise SystemExit(main())
