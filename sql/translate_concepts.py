#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
OMOP CDM concept_name -> concept_name_cn LLM translation script.
Single-threaded for maximum reliability on single-GPU LLM server.
Numbered format (ID|translation) for robust parsing.
"""

import psycopg2
import requests
import time
import sys
from psycopg2.extras import execute_values
from datetime import datetime

# ========== CONFIG ==========
DB_CONFIG = {
    'host': 'localhost', 'port': 5432,
    'dbname': 'omop_cdm_54', 'user': 'postgres', 'password': 'postgres'
}
LLM_URL = 'http://192.168.0.214:8802/v1/chat/completions'
LLM_HEADERS = {
    'Authorization': 'Bearer 467e395934ab0b80da2b4f9cc9df28a51fbda2fc184e3e0d',
    'Content-Type': 'application/json'
}

BATCH_SIZE = 50          # terms per LLM request
USE_RAG = True           # RAG mode (stable, server doesn't crash)
COMMIT_EVERY = 500       # commit to DB every N translated terms
REQUEST_TIMEOUT = 120    # seconds per LLM request
MAX_RETRIES = 3          # retries per batch before splitting
LOG_FILE = r'D:\d\sql\translate_progress.log'

# ========== HELPERS ==========
def log(msg):
    line = f'[{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}] {msg}'
    print(line, flush=True)
    try:
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except:
        pass

def get_db_conn():
    return psycopg2.connect(**DB_CONFIG)

def get_pending_count(cur):
    cur.execute("SELECT count(*) FROM omop_cdm_54.concept WHERE concept_name_cn IS NULL OR concept_name_cn = ''")
    return cur.fetchone()[0]

def fetch_batch(cur, batch_size):
    cur.execute("""
        SELECT concept_id, concept_name 
        FROM omop_cdm_54.concept 
        WHERE concept_name_cn IS NULL OR concept_name_cn = ''
        ORDER BY concept_id 
        LIMIT %s
    """, (batch_size,))
    return cur.fetchall()

def call_llm(terms):
    """Call LLM API. Returns dict {1: trans, 2: trans, ...} (1-indexed)."""
    prompt = '将以下编号的英文医学术语翻译为中文。输出格式：编号|中文翻译，每行一个，保持编号顺序不变。\n' + \
             '\n'.join(f'{i+1}|{t}' for i, t in enumerate(terms))
    payload = {
        'model': 'default',
        'messages': [{'role': 'user', 'content': prompt}],
        'temperature': 0.1,
        'max_tokens': 4000,
        'use_rag': USE_RAG
    }
    resp = requests.post(LLM_URL, json=payload, headers=LLM_HEADERS, timeout=REQUEST_TIMEOUT)
    if resp.status_code != 200:
        raise Exception(f'HTTP {resp.status_code}: {resp.text[:200]}')
    content = resp.json()['choices'][0]['message']['content']
    results = {}
    for line in content.strip().split('\n'):
        line = line.strip()
        if not line:
            continue
        parts = line.split('|', 1)
        if len(parts) == 2:
            try:
                idx = int(parts[0].strip())
                trans = parts[1].strip()
                if trans:
                    results[idx] = trans
            except ValueError:
                continue
    return results

def translate_with_retry(terms):
    """Translate terms with retry and split. Returns list of translations (same order as input)."""
    n = len(terms)
    
    for attempt in range(MAX_RETRIES):
        try:
            results = call_llm(terms)
            if results and len(results) >= n * 0.85:
                # At least 85% matched - fill missing with English
                return [results.get(i + 1, terms[i]) for i in range(n)]
            # Not enough matches, retry
            if attempt < MAX_RETRIES - 1:
                time.sleep(2)
        except Exception:
            if attempt < MAX_RETRIES - 1:
                time.sleep(3)
            else:
                break
    
    # All retries failed - try splitting in half
    if n > 10:
        mid = n // 2
        left = translate_with_retry(terms[:mid])
        time.sleep(1)
        right = translate_with_retry(terms[mid:])
        return left + right
    
    # Final fallback: use English
    return list(terms)

def commit_translations(cur, conn, translations):
    """translations = list of (concept_id, translation)"""
    if not translations:
        return 0
    execute_values(
        cur,
        """UPDATE omop_cdm_54.concept 
           SET concept_name_cn = data.translation 
           FROM (VALUES %s) AS data (cid, translation) 
           WHERE concept.concept_id = data.cid::bigint""",
        [(str(cid), trans) for cid, trans in translations]
    )
    conn.commit()
    return len(translations)

# ========== MAIN ==========
def main():
    log('=' * 60)
    log('OMOP CDM concept_name LLM translation started')
    log(f'Config: batch={BATCH_SIZE}, rag={USE_RAG}, commit_every={COMMIT_EVERY}')
    
    conn = get_db_conn()
    cur = conn.cursor()
    
    total_pending = get_pending_count(cur)
    total_done = 0
    batch_num = 0
    start_time = time.time()
    pending = []  # buffer for DB commit
    
    log(f'Pending: {total_pending:,} concepts to translate')
    log(f'Estimated: ~{total_pending / 1.2 / 3600:.0f}h ({total_pending / 1.2 / 3600 / 24:.0f}d) at 1.2 terms/sec')
    
    while True:
        # Fetch next batch
        try:
            rows = fetch_batch(cur, BATCH_SIZE)
        except Exception as e:
            log(f'DB error, reconnecting: {e}')
            time.sleep(5)
            conn = get_db_conn()
            cur = conn.cursor()
            continue
        
        if not rows:
            # Final commit
            if pending:
                commit_translations(cur, conn, pending)
                pending = []
            log('All concepts translated!')
            break
        
        concept_ids = [r[0] for r in rows]
        terms = [r[1] for r in rows]
        batch_num += 1
        
        # Translate
        try:
            translations = translate_with_retry(terms)
            for cid, trans in zip(concept_ids, translations):
                pending.append((cid, trans))
            total_done += len(concept_ids)
        except Exception as e:
            log(f'  Batch {batch_num}: FAILED - {str(e)[:120]}, using English fallback')
            for cid, term in zip(concept_ids, terms):
                pending.append((cid, term))
            total_done += len(concept_ids)
        
        # Commit periodically
        if len(pending) >= COMMIT_EVERY:
            try:
                committed = commit_translations(cur, conn, pending)
                pending = []
            except Exception as e:
                log(f'DB commit error, reconnecting: {e}')
                time.sleep(5)
                conn = get_db_conn()
                cur = conn.cursor()
                commit_translations(cur, conn, pending)
                pending = []
            
            elapsed = time.time() - start_time
            rate = total_done / elapsed if elapsed > 0 else 0
            remaining = total_pending - total_done
            eta_h = remaining / rate / 3600 if rate > 0 else 0
            
            log(f'Progress: {total_done:,}/{total_pending:,} ({total_done/total_pending*100:.2f}%) '
                f'rate={rate:.1f}/s ETA={eta_h:.0f}h ({eta_h/24:.0f}d)')
    
    elapsed = time.time() - start_time
    log(f'DONE! {total_done:,} translated in {elapsed/3600:.1f}h')
    cur.close()
    conn.close()

if __name__ == '__main__':
    main()
