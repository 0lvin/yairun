---
name: code-validation
description: Run pre-commit checks and pytest to validate code quality, check formatting, test results, and provide improvement recommendations.
---

# Code Validation Skill

When this skill is activated, you must perform the following validation workflow:

1. **Run Pre-Commit Checks:**
   Execute `pre-commit run --all-files` to check code formatting, linting, type safety, and static analysis.
2. **Run Test Suite:**
   Execute `pytest` (or `.venv/bin/pytest`) to verify all unit tests pass successfully.
3. **Analyze & Recommend:**
   - Review any failures, warnings, or formatting issues from pre-commit and pytest.
   - Provide clear, actionable recommendations on how to fix issues and improve code quality, performance, or maintainability.
