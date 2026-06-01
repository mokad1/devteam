# Task: Build a String Calculator

Build a Python module `calculator.py` that implements a string calculator with the following requirements:

## Requirements

1. **Basic addition**: Given a string of comma-separated numbers, return their sum.
   - `"1,2,3"` → `6`
   - `""` → `0`
   - `"5"` → `5`

2. **Newline support**: Numbers can also be delimited by newlines.
   - `"1\n2,3"` → `6`

3. **Custom delimiters**: The input can optionally specify a custom delimiter on the first line.
   - `"//;\n1;2;3"` → `6` (delimiter is `;`)

4. **Negative number rejection**: If any number is negative, raise a `ValueError` listing all negative numbers found.
   - `"1,-2,3,-4"` → `ValueError("negatives not allowed: -2, -4")`

5. **Ignore numbers > 1000**: Numbers larger than 1000 should be ignored.
   - `"2,1001,3"` → `5`

## Constraints

- Use Python 3.10+
- No external dependencies
- Include type hints
- Include a `test_calculator.py` using pytest that covers all requirements

## Acceptance Criteria

- [ ] All five requirements above are implemented correctly
- [ ] Empty string returns 0
- [ ] Single number returns itself
- [ ] Custom delimiters work with any single character
- [ ] Negative numbers raise ValueError with all negatives listed
- [ ] Numbers > 1000 are skipped
- [ ] Tests pass with `pytest test_calculator.py`
