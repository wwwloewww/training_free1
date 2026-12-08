"""Preregistered Stage1B decisions, independent of model and transport code."""
import random

SEEDS=(42,43,44)
BUDGET=80000000
MAX_GENERATIONS=15


def balanced_screen(rows):
    rng=random.Random(42);chosen=[]
    for label in ('accept','reject'):
        group=sorted((r for r in rows if r['outcome']==label),key=lambda r:r['question_id'])
        chosen+=rng.sample(group,5)
    rng.shuffle(chosen)
    assert len({r['question_id'] for r in chosen})==10
    return chosen


def screen_passed(summary):
    return summary['n']==10 and summary['valid_label_rate']>=.8 and summary['accuracy']>=.4


def select_it(admissions):
    eligible=[r for r in admissions if r.get('valid_parent') and r.get('eligible_explicit_meta_change')
              and r.get('source_val_accuracy') is not None]
    return min(eligible,key=lambda r:(-r['source_val_accuracy'],r['generation_id'])) if eligible else None
