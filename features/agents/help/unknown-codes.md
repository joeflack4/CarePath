# Unknown test codes

## Why it happens
Each lab may send its own short codes, such as HGB, instead of the standard LOINC code. CarePath doesn't know a lab's own code until it has been matched to a standard one. Until then every message that uses it is rejected with "unknown test code".

## What to do
Read the message. Look the lab's name for the test up with find_standard_test, and compare the unit too. If both fit one test, ask to match the code with add_code_match. A person decides. After it is approved, replay the message.

## When not to match a code
Don't match a code when the message gives no name for the test, when the name belongs to a different test, or when the unit differs. A value that looks right is not evidence: many tests have similar numbers. Hand the case over and say what the lab has to explain.
