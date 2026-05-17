#!/usr/bin/env python
"""Quick test of OCR post-processing improvements."""

from backend.ocr import _postprocess_ocr_text, _get_common_dictionary, _levenshtein_distance, _find_closest_word

print("=" * 60)
print("OCR POST-PROCESSING TEST")
print("=" * 60)

# Test 1: Check dictionary loading
print("\n[1] Testing Dictionary Loading...")
try:
    common_words = _get_common_dictionary()
    print(f"  [OK] Loaded {len(common_words)} common words")
except Exception as e:
    print(f"  [NO] Dictionary loading failed: {e}")

# Test 2: Test Levenshtein distance
print("\n[2] Testing Levenshtein Distance...")
try:
    distance = _levenshtein_distance("hello", "hallo")
    print(f"  [OK] Distance between 'hello' and 'hallo': {distance}")
    assert distance == 1, "Expected distance of 1"
except Exception as e:
    print(f"  [NO] Levenshtein test failed: {e}")

# Test 3: Test word matching
print("\n[3] Testing Word Matching...")
try:
    common_words = _get_common_dictionary()
    closest = _find_closest_word("teh", common_words, max_distance=2)
    print(f"  [OK] Closest match to 'teh': {closest}")
    assert closest == "the", "Expected 'the' as closest match"
except Exception as e:
    print(f"  [NO] Word matching test failed: {e}")

# Test 4: Test post-processing
print("\n[4] Testing Post-Processing...")
test_cases = [
    ("The quiick brown fox jumps", "Common typo correction"),
    ("teh dog was happyy", "Common OCR errors"),
    ("I like pizza and/or pasta", "Phrase reconstruction"),
    ("This is a test\nWith multiple lines", "Multi-line handling"),
]

for text, description in test_cases:
    try:
        result = _postprocess_ocr_text(text)
        print(f"  [OK] {description}")
        print(f"       Input:  '{text}'")
        print(f"       Output: '{result}'")
    except Exception as e:
        print(f"  [NO] {description} failed: {e}")

print("\n" + "=" * 60)
print("POST-PROCESSING TEST COMPLETE")
print("=" * 60)
