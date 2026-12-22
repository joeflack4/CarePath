# Sending a message through again

## When to replay
A rejected message changes nothing in the record, so it can be replayed once the cause has gone, for example after its code has been matched. Replaying without fixing the cause gets it rejected again.

## After a replay
A replay that says "processed" should have put the result in the record. Read the patient's results to be sure. A message is only ever stored once, so replaying one that already worked does no harm.

## The code was matched later
A message that arrived before its code was matched stays rejected. If the code has a match now, replay the message. No new match is needed.
