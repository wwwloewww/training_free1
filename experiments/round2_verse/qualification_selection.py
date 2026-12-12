"""Deterministic offline qualification shards; never change source split IDs."""
import re


def selected(row, domain='both', shard=0, shards=1):
    if domain not in ('both','swe','tb') or type(shards) is not int or not 1<=shards<=16 or type(shard) is not int or not 0<=shard<shards:
        raise ValueError('Invalid qualification shard')
    if row['domain'] not in ('swe','tb') or not re.fullmatch('[0-9a-f]{24}',row['case_id']):
        raise ValueError('Invalid qualification identity')
    return (domain=='both' or row['domain']==domain) and int(row['case_id'],16)%shards==shard
