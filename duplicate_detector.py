"""
duplicate_detector.py
Advanced duplicate question detection using multiple similarity algorithms
"""

import difflib
from typing import List, Dict, Tuple, Optional
from thefuzz import fuzz
import re


def normalize_text(text: str) -> str:
    """Normalize text for comparison"""
    if not text:
        return ""
    
    # Convert to lowercase
    text = text.lower()
    # Remove punctuation
    text = re.sub(r'[^\w\s]', '', text)
    # Normalize whitespace
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


def calculate_string_similarity(text1: str, text2: str) -> float:
    """Calculate string similarity using difflib (Dice coefficient)"""
    return difflib.SequenceMatcher(None, text1, text2).ratio()


def calculate_jaccard_similarity(text1: str, text2: str) -> float:
    """Calculate Jaccard similarity (token-based)"""
    tokens1 = set(text1.split())
    tokens2 = set(text2.split())
    
    if not tokens1 and not tokens2:
        return 1.0
    if not tokens1 or not tokens2:
        return 0.0
    
    intersection = tokens1.intersection(tokens2)
    union = tokens1.union(tokens2)
    
    return len(intersection) / len(union) if union else 0.0


def calculate_levenshtein_similarity(text1: str, text2: str) -> float:
    """Calculate normalized Levenshtein similarity using fuzz"""
    return fuzz.ratio(text1, text2) / 100.0


def calculate_options_similarity(q1: Dict, q2: Dict) -> float:
    """Calculate similarity between question options"""
    options1 = [
        normalize_text(q1.get('option_a', '')),
        normalize_text(q1.get('option_b', '')),
        normalize_text(q1.get('option_c', '')),
        normalize_text(q1.get('option_d', ''))
    ]
    options1 = [o for o in options1 if o]
    
    options2 = [
        normalize_text(q2.get('option_a', '')),
        normalize_text(q2.get('option_b', '')),
        normalize_text(q2.get('option_c', '')),
        normalize_text(q2.get('option_d', ''))
    ]
    options2 = [o for o in options2 if o]
    
    if not options1 or not options2:
        return 0.0
    
    total_sim = 0.0
    count = 0
    
    for opt1 in options1:
        for opt2 in options2:
            total_sim += calculate_string_similarity(opt1, opt2)
            count += 1
    
    return total_sim / count if count > 0 else 0.0


def calculate_similarity(q1: Dict, q2: Dict) -> Dict[str, float]:
    """
    Calculate similarity between two questions using multiple methods
    
    Returns:
        Dict with similarity scores: overall, string, jaccard, levenshtein, options
    """
    text1 = normalize_text(q1.get('question', ''))
    text2 = normalize_text(q2.get('question', ''))
    
    # Method 1: String similarity (Dice coefficient)
    string_sim = calculate_string_similarity(text1, text2)
    
    # Method 2: Jaccard similarity (token-based)
    jaccard_sim = calculate_jaccard_similarity(text1, text2)
    
    # Method 3: Levenshtein distance (normalized)
    levenshtein_sim = calculate_levenshtein_similarity(text1, text2)
    
    # Method 4: Options similarity
    options_sim = calculate_options_similarity(q1, q2)
    
    # Weighted average
    overall_sim = (
        string_sim * 0.4 +
        jaccard_sim * 0.3 +
        levenshtein_sim * 0.2 +
        options_sim * 0.1
    )
    
    return {
        'overall': overall_sim,
        'string': string_sim,
        'jaccard': jaccard_sim,
        'levenshtein': levenshtein_sim,
        'options': options_sim
    }


def is_duplicate(
    question: Dict,
    existing_questions: List[Dict],
    threshold: float = 0.75
) -> Optional[Tuple[Dict, Dict]]:
    """
    Check if a question is duplicate of any in existing list
    
    Returns:
        Tuple of (matching_question, similarity_scores) or None
    """
    for existing in existing_questions:
        similarity = calculate_similarity(question, existing)
        
        if similarity['overall'] >= threshold:
            return (existing, similarity)
    
    return None


def find_duplicates(
    questions: List[Dict],
    threshold: float = 0.75
) -> List[Dict]:
    """
    Find all duplicate questions in a list
    
    Returns:
        List of duplicate groups with indices and questions
    """
    duplicate_groups = []
    processed = set()
    
    print(f"[Duplicate Detection] Analyzing {len(questions)} questions with threshold {threshold}...")
    
    for i in range(len(questions)):
        if i in processed:
            continue
        
        group = [i]
        
        for j in range(i + 1, len(questions)):
            if j in processed:
                continue
            
            similarity = calculate_similarity(questions[i], questions[j])
            
            if similarity['overall'] >= threshold:
                group.append(j)
                processed.add(j)
        
        if len(group) > 1:
            duplicate_groups.append({
                'indices': group,
                'questions': [questions[idx] for idx in group],
                'representative': questions[i]
            })
            processed.add(i)
    
    print(f"[Duplicate Detection] Found {len(duplicate_groups)} duplicate groups")
    
    return duplicate_groups


def remove_duplicates(
    questions: List[Dict],
    threshold: float = 0.75
) -> Dict:
    """
    Remove duplicates from question list
    
    Returns:
        Dict with unique questions, removed questions, and stats
    """
    unique = []
    removed = []
    
    for question in questions:
        duplicate = is_duplicate(question, unique, threshold)
        
        if duplicate:
            matched_question, similarity = duplicate
            removed.append({
                'question': question,
                'matched_with': matched_question,
                'similarity': similarity
            })
        else:
            unique.append(question)
    
    stats = {
        'original': len(questions),
        'unique': len(unique),
        'removed': len(removed),
        'removal_rate': f"{(len(removed) / len(questions) * 100):.2f}%" if questions else "0%"
    }
    
    print(f"[Duplicate Removal] Kept {len(unique)} unique, removed {len(removed)} duplicates")
    
    return {
        'unique': unique,
        'removed': removed,
        'stats': stats
    }


def generate_duplicate_report(
    questions: List[Dict],
    threshold: float = 0.75
) -> Dict:
    """
    Generate comprehensive duplicate detection report
    
    Returns:
        Detailed report with summary, groups, unique and removed questions
    """
    duplicate_groups = find_duplicates(questions, threshold)
    result = remove_duplicates(questions, threshold)
    
    return {
        'summary': result['stats'],
        'duplicate_groups': duplicate_groups,
        'unique_questions': result['unique'],
        'removed_questions': result['removed']
    }


# Example usage
if __name__ == "__main__":
    # Test data
    test_questions = [
        {
            "question": "What is the capital of France?",
            "option_a": "London",
            "option_b": "Paris",
            "option_c": "Berlin",
            "option_d": "Madrid"
        },
        {
            "question": "What is the capital city of France?",
            "option_a": "London",
            "option_b": "Paris",
            "option_c": "Berlin",
            "option_d": "Rome"
        },
        {
            "question": "What is the largest planet?",
            "option_a": "Earth",
            "option_b": "Mars",
            "option_c": "Jupiter",
            "option_d": "Saturn"
        }
    ]
    
    # Test duplicate detection
    report = generate_duplicate_report(test_questions, threshold=0.75)
    
    print("\n=== Duplicate Detection Report ===")
    print(f"Summary: {report['summary']}")
    print(f"Duplicate Groups: {len(report['duplicate_groups'])}")
    print(f"Unique Questions: {len(report['unique_questions'])}")
    print(f"Removed Questions: {len(report['removed_questions'])}")
