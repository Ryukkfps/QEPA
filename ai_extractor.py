"""
ai_extractor.py
Handles:
  - Smart text chunking (mirrors getSmartChunks from parseQuestions.js)
  - Mistral AI calls to extract MCQs from each chunk  ← now PARALLEL
  - Advanced duplicate detection using multiple similarity algorithms
  - Duplicate/similar question detection (text-match & AI mode)
"""

import os
import re
import json
import time
import difflib
import threading
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed
from dotenv import load_dotenv
from duplicate_detector import remove_duplicates, find_duplicates

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), ".env"))

CHUNK_SIZE    = 2000
CHUNK_OVERLAP = 600
MAX_CHUNK_SIZE = 2800

STORY_FLOOR   = 50

# Max parallel Mistral API calls. Keep ≤5 to respect rate limits.
CHUNK_WORKERS  = int(os.getenv("CHUNK_WORKERS",  "4"))
# Max parallel stories inside one IDML file.
STORY_WORKERS  = int(os.getenv("STORY_WORKERS",  "3"))

# --------------------------------------------------------------------------- #
#  Chunking
# --------------------------------------------------------------------------- #

def get_smart_chunks(
    text: str,
    base_size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
    max_size: int = MAX_CHUNK_SIZE,
) -> list[str]:
    """
    Split text into overlapping chunks.  Each chunk boundary is extended
    to include the last option-D marker within max_size, so no question
    is split across chunks.
    """
    chunks: list[str] = []
    i = 0
    d_pattern = re.compile(r"\(?[Dd][).]")

    while i < len(text):
        end = min(i + base_size, len(text))
        extended = end

        # Find the last D-option marker before i + max_size
        for m in d_pattern.finditer(text, i):
            if m.start() > i + max_size:
                break
            if m.start() > end:
                extended = min(m.start() + 5, len(text))

        chunks.append(text[i:extended])
        i += base_size - overlap

    return chunks


# --------------------------------------------------------------------------- #
#  Deduplication helpers
# --------------------------------------------------------------------------- #

def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


def is_duplicate(
    question_obj: dict,
    existing: list[dict],
    threshold: float = 0.75,
) -> bool:
    for q in existing:
        if _similarity(question_obj.get("question", ""), q.get("question", "")) >= threshold:
            return True
    return False


# --------------------------------------------------------------------------- #
#  Mistral API helpers
# --------------------------------------------------------------------------- #

def _mistral_chat(messages: list[dict], max_tokens: int = 3000, retries: int = 3) -> str:
    """Call Mistral chat completions with exponential back-off on 429."""
    api_key = os.getenv("MISTRAL_API_KEY", "")
    delay = 2.0
    for attempt in range(retries):
        try:
            resp = requests.post(
                "https://api.mistral.ai/v1/chat/completions",
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}",
                },
                json={
                    "model": "mistral-medium-latest",
                    "messages": messages,
                    "temperature": 0,
                    "max_tokens": max_tokens,
                },
                timeout=60,
            )
            if resp.status_code == 429:
                print(f"[AI] Rate limited. Retrying in {delay}s …")
                time.sleep(delay)
                delay *= 2
                continue
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]
        except requests.RequestException as e:
            if attempt == retries - 1:
                raise
            print(f"[AI] Request error: {e}. Retrying …")
            time.sleep(delay)
            delay *= 2
    return ""


def _parse_json_array(text: str) -> list:
    """Extract the first JSON array found in *text*."""
    match = re.search(r"\[[\s\S]*\]", text)
    if not match:
        return []
    try:
        return json.loads(match.group())
    except json.JSONDecodeError:
        return []


# --------------------------------------------------------------------------- #
#  Main extraction
# --------------------------------------------------------------------------- #

def _build_prompt(chunk: str, english_only: bool = False) -> str:
    instr = "Extract all multiple-choice questions from the following text.\n"
    if english_only:
        instr += (
            "NOTE: The text may contain legacy font artifacts (gibberish/non-English characters). "
            "Please ignore those fragments and extract ONLY the valid English multiple-choice questions.\n"
        )

    return (
        instr +
        "Return ONLY a JSON array in this exact format (no extra text):\n"
        "[\n"
        "  {\n"
        '    "question_number": "...",\n'
        '    "question": "...",\n'
        '    "option_a": "...",\n'
        '    "option_b": "...",\n'
        '    "option_c": "...",\n'
        '    "option_d": "..."\n'
        "  }\n"
        "]\n\n"
        f'Text:\n\"\"\"\n{chunk}\n\"\"\"'
    )


def _process_chunk(idx: int, total: int, chunk: str,
                   done_counter: list, lock: threading.Lock,
                   progress_callback, english_only: bool = False) -> tuple[int, list]:
    """
    Worker: call Mistral for one chunk, return (original_index, questions).
    Thread-safe progress reporting via a shared counter + lock.
    """
    try:
        raw = _mistral_chat(
            messages=[
                {"role": "system", "content": "You are an AI trained to extract MCQs from text."},
                {"role": "user",   "content": _build_prompt(chunk, english_only=english_only)},
            ]
        )
        questions = _parse_json_array(raw)
        
        # Debugging: if nothing found, log the raw response to help troubleshoot
        if not questions and len(chunk) > 100:
            print(f"[AI] Chunk {idx} (len {len(chunk)}) -> 0 questions found. Raw AI response snippet: {repr(raw[:100])}...")
    except Exception as e:
        print(f"[AI] Chunk {idx} error: {e}")
        questions = []

    with lock:
        done_counter[0] += 1
        done = done_counter[0]
        msg = f"Chunk {done}/{total} done ({len(questions)} Qs) — {done_counter[0]*100//total}% complete"
        print(f"[AI] {msg}")
        if progress_callback:
            progress_callback(done, total, msg)

    return idx, questions


def extract_questions_from_text(
    text: str,
    progress_callback=None,
    max_workers: int = CHUNK_WORKERS,
    english_only: bool = False,
) -> list[dict]:
    """
    Extract MCQs from *text* using Mistral AI.

    Chunks are processed in PARALLEL (ThreadPoolExecutor).
    progress_callback(done, total, message) is called from worker threads.
    Returns a list of dicts: {question, option_a, option_b, option_c, option_d}
    """
    if len(text) < STORY_FLOOR:
        return []

    chunks = get_smart_chunks(text)
    total  = len(chunks)
    print(f"[AI] Submitting {total} chunk(s) with {min(max_workers, total)} workers …")

    # Shared counter for progress (list so it's mutable inside closures)
    done_counter: list[int] = [0]
    lock = threading.Lock()

    # index → raw question list, preserving order for deterministic dedup
    results: dict[int, list] = {}

    with ThreadPoolExecutor(max_workers=min(max_workers, total)) as pool:
        futures = {
            pool.submit(
                _process_chunk, idx, total, chunk,
                done_counter, lock, progress_callback,
                english_only=english_only
            ): idx
            for idx, chunk in enumerate(chunks)
        }
        for future in as_completed(futures):
            orig_idx, questions = future.result()
            results[orig_idx] = questions

    # Merge in original chunk order
    # NOTE: We keep ALL results now (no silent fuzzy dedup) to prevent data loss.
    # We only skip exact signature matches to handle overlap regions.
    all_questions: list[dict] = []
    seen_hashes: set[int] = set()
    
    for idx in range(total):
        for q in results.get(idx, []):
            # Create a stable hash of the question content
            txt = f"{q.get('question','')}|{q.get('option_a','')}|{q.get('option_b','')}".lower().strip()
            h = hash(txt)
            if h not in seen_hashes:
                seen_hashes.add(h)
                all_questions.append(q)
            else:
                print(f"[AI] Overlap duplicate skipped: {q.get('question','')[:60]}")

    # Advanced duplicate detection and removal
    print(f"\n[Advanced Duplicate Detection] Starting with {len(all_questions)} questions...")
    dedup_result = remove_duplicates(all_questions, threshold=0.75)
    
    print(f"\n[Deduplication Summary]")
    print(f"  Original questions: {dedup_result['stats']['original']}")
    print(f"  Unique questions: {dedup_result['stats']['unique']}")
    print(f"  Duplicates removed: {dedup_result['stats']['removed']}")
    print(f"  Removal rate: {dedup_result['stats']['removal_rate']}")
    
    return dedup_result['unique']


# --------------------------------------------------------------------------- #
#  Duplicate highlighting helpers (used by the GUI)
# --------------------------------------------------------------------------- #

def find_text_duplicates(
    questions: list[dict],
    threshold: float = 0.75,
) -> dict[int, list[int]]:
    """
    Compare every pair of questions using difflib.
    Returns a dict mapping question index → list of similar question indices.
    Only indices where similarity >= threshold are included.
    """
    groups: dict[int, list[int]] = {}
    n = len(questions)
    for i in range(n):
        for j in range(i + 1, n):
            sim = _similarity(
                questions[i].get("question", ""),
                questions[j].get("question", ""),
            )
            if sim >= threshold:
                groups.setdefault(i, []).append(j)
                groups.setdefault(j, []).append(i)
    return groups


def find_ai_duplicates(questions: list[dict]) -> dict[int, int]:
    """
    Ask Mistral to group semantically similar questions.
    Returns a dict mapping question index → group_id (int, 0-based).
    Questions not in any group are absent from the dict.
    """
    if not questions:
        return {}

    # Build a compact list for the prompt
    q_list = "\n".join(
        f"{i}. {q.get('question', '')[:120]}"
        for i, q in enumerate(questions)
    )

    prompt = (
        "Below is a numbered list of exam questions.\n"
        "Identify groups of questions that are semantically similar or near-duplicate.\n"
        "Return ONLY a JSON array of arrays, where each inner array contains the indices "
        "(0-based integers) of questions in the same similarity group.\n"
        "Only include groups with 2 or more questions. Example:\n"
        "[[0, 3], [1, 5, 7]]\n\n"
        f"Questions:\n{q_list}"
    )

    try:
        raw = _mistral_chat(
            messages=[
                {"role": "system", "content": "You are an AI that detects duplicate or similar exam questions."},
                {"role": "user", "content": prompt},
            ],
            max_tokens=2000,
        )
        groups_raw = _parse_json_array(raw)
    except Exception as e:
        print(f"[AI Duplicate] Error: {e}")
        return {}

    # Flatten into index → group_id
    result: dict[int, int] = {}
    for group_id, group in enumerate(groups_raw):
        if isinstance(group, list) and len(group) >= 2:
            for idx in group:
                if isinstance(idx, int) and 0 <= idx < len(questions):
                    result[idx] = group_id
    return result
