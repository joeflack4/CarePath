# Unknown test codes

## Why it happens
Each lab may send its own short codes, such as HGB, instead of the standard LOINC code. CarePath doesn't know a lab's own code until it has been matched to a standard one. Until then every message that uses it is rejected with "unknown test code".

## What to do
Read the message. Look the lab's name for the test up with find_standard_test, and compare the unit too. If both fit one test, ask to match the code with add_code_match. A person decides.

Then look at the lab's other codes in the message. read_message shows what each is matched to now. If that isn't the test the lab names, the match is out of date: if the name and unit fit one standard test, ask for that match too, and it replaces the old one. Once every code is right, replay the message.

## When not to match a code
Don't match a code when the message gives no name for the test, when the name belongs to a different test, or when the unit differs. A value that looks right is not evidence: many tests have similar numbers. Hand the case over and say what the lab has to explain.

## When an approved match may be replaced
Labs sometimes give an old code to another test. A match may only be replaced if the lab's own name for the test and its unit both fit the new one. A note about a new code list is a reason to look, not enough by itself. The person who decides sees that it replaces an earlier match. If the name doesn't show which test it is now, don't match or replay anything, and hand the case over: the old match would file the result as the wrong test.
