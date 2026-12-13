"""Pinned offline IMO grader in its trusted CPU image; no model transport."""
from pathlib import Path
import json
import sys
from .imo_domain import IMOGradingAdapter


def main():
    assert sys.platform=='linux'
    plan=json.loads(Path('/grade-input/predictions.json').read_text())
    adapter=IMOGradingAdapter('/code/frozen-imo-split-manifest.json','/code/pinned-evaluators')
    adapter.load_partition('imo_swap_validation','/private-imo/val.csv')
    result=adapter.grade_many(plan['ids'],plan['predictions'])
    Path('/grade-output/metrics.json').write_text(json.dumps(result,indent=2)+'\n')


if __name__=='__main__':main()
