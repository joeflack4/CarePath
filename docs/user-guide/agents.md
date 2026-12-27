# Agents

[User guide](README.md) · Only for [the admin](admin.md) · Next: [Guidelines](guidelines.md)

A clinic writes that a lab result never arrived. An **agent**, an AI model that can use a few tools, finds out why and tries to fix
it. The Agents tab shows how well that goes, and lets you try it. Everything is synthetic, and nothing is sent to anyone.

![The Results page: what the agent said it fixed, and what the record confirms](../media/user-guide/agents-results.png)

## Results: did it really fix it?

An agent can say "fixed" when nothing changed. So after every case, code compares the lab's message with the patient's record.

- **The agent said it fixed** is what it claimed. **The record confirms** is what is really there.
- **False successes** are the cases in between. Choose one to see each step, and where it went wrong.
- **Version 1** believes what its tools tell it. **Version 2** can read the patient's record, and the server refuses its claims while
  the record doesn't agree.
- **Planted fault** means that we made a tool misbehave on purpose, to see whether the agent notices.

These are recordings of real runs, with the date and the model. A script played the person who approves.

**A second opinion** is at the end of the page. Fixed rules decide when a person must look. Jev, a small decision model, answers the same question
beside them, and the page compares the two. You also see its answer when you approve a change or review a result.

## Queue: what waits for a person

One list, most urgent first: changes that need your approval, cases the agent handed over, unusual lab results, requests that patients
passed on from the chat, and code matches that look wrong when checked again 7 and 30 days later.

![The queue, with an unusual result and the words a model wrote about it](../media/user-guide/agents-queue.png)

For an unusual result, the page shows why it was flagged, what a model wrote for the patient, and what the server checked in those words. You
choose: send them, send the standard wording, or close it. With **Change the words** you write your own. They have to pass the same checks before you can send them. Until then the patient hears nothing. To try it, pick a result at the top of
the page and choose **Have the lab send it**.

For a match that looks wrong, the page shows why, the results read with it, and **Undo this match**. If the match is right, choose **Mark as done**.

On the live site the values can almost never be compared: the patient record there is kept in memory, so after a week the results are nearly
always gone. Mostly only the lab's name and unit can be checked again.

When a patient misses a result, choose **Have the agent look for it**. It takes the lab's newest rejected message for that patient and works on it as
a case, with your approval where it needs one. If there is no such message, the request stays in the list for you.

The model explains what a test measures and where the value lies. It doesn't diagnose. When the rules find nothing unusual, the patient gets standard
wording at once, unless Jev asks for a person. To see that, have the lab send **Inside its range, but falling every time**.

## Try it

1. Choose **Try it**, pick a test case, and choose **Start the case**. The first one is a good start.
2. Watch the steps. Each shows what the agent did, and the rule that allowed or stopped it.
3. When it wants to match the lab's code to a standard one, it waits for you. The page shows the exact change, and what the server
   checked. Choose **Approve** or **Refuse**.
4. When the case ends, compare **What the agent said** with **What the record shows**. If it was fixed, the link opens the patient's
   page, where the result is now.

![A case that waits for approval, with the exact change and the server's checks](../media/user-guide/agents-approve.png)

<details>
<summary>Video</summary>

![Starting a case, approving the change, and finding the result on the patient's page](../media/user-guide/agents-try-video.gif)

</details>

The agent uses a real AI model, so it doesn't always do the same thing, and sometimes it gets a case wrong. There is a limit on how many
cases can be started in a day.

## Controls

Each tool can be **on**, **ask** or **off**, and you can pause the agent. Try switching **Match a lab's own test code to a standard one** off
and starting the first case again: the agent has to hand it to a person.

![The switches for each tool](../media/user-guide/agents-controls.png)

Your switches and cases are yours alone. Other visitors don't see them.

## Experiments: what the chat answers

An **experiment** asks the chat a fixed set of questions, judges every answer, and keeps the numbers and the conversations. All questions
and patients are synthetic. *The numbers in the pictures below are made up, to show the pages.*

![All experiments, with their latest rates](../media/user-guide/agents-experiments.png)

- **All experiments** shows each question, when it last ran, and its latest rates. A rate comes with its counts and a likely range, such
  as "57 of 60 (95%, likely 86% to 98%)". Small sets have wide ranges.
- **One experiment** lists its runs, newest first, with the model, versions, cost and time. Runs that don't count, and **mock runs**
  (answered by a script, not a model), are marked.
- **Over time**, on an experiment's page, draws one line for each measure: see below.
- **Acceptable and target:** each result says whether it is below acceptable, acceptable, or has reached the target. With few questions a
  miss can be chance, and the page says so when it can. A value that isn't approved yet is called a proposal.
- **One run** has the totals and every conversation. Show only the failures, or only those that failed one measure.

![One run: the totals for each measure, and its conversations](../media/user-guide/agents-experiment-run.png)

- **One conversation** shows the question, the answer, what was expected, and why each measure passed or failed. **What the chat knew**
  is the record that the model saw, so you can check the answer yourself.

![One conversation, and how it was judged](../media/user-guide/agents-experiment-session.png)

<details>
<summary>Video</summary>

![From the list of experiments to one failed conversation](../media/user-guide/agents-experiments-video.gif)

</details>

### Over time

The chart shows whether a change made things better or worse. *The numbers in this picture are made up.*

![A line for each measure, with marks where the prompt and the questions changed](../media/user-guide/agents-experiment-chart.png)

- **Each point is one run.** Only runs that count are drawn, and runs are never added together.
- **Choose the questions** where there are two sets. Those kept aside are shown first, because the others are used while changing the
  chat.
- **Choose the time:** the last 7 days, last month, last 3 months or all time. Switch lines on and off with the boxes.
- **Numbered marks** show where the prompt, model, app or questions changed, and the list below says what. A line isn't joined across a
  new version of the questions or the judging.
- **Show one line alone** to see its acceptable value as a thin line.
- **Point at a run** to read its numbers, and click to open it. On a phone, tap it and choose **Open this run**. The arrow keys work
  too, and **The numbers as a table** has everything in words.

<details>
<summary>Video</summary>

![Choosing the time and the lines, and opening a run](../media/user-guide/agents-experiment-chart-video.gif)

</details>

There is no button to start a run, because each one costs money and anyone can sign in as the admin. Only the owner can start one,
[with a workflow on GitHub](../design-experiments.md#who-may-start-a-run). A run that is going on shows how far it is.

### Recorded tests

Below the experiments are the tests that were run by hand, before experiments or beside them: the lost results agent, the review of new
results, who should handle a request, the chat's facts, the models' use of tools, the judge and the rate limits.

![A recorded test of the agent, with both versions held against what is acceptable](../media/user-guide/agents-recorded.png)

- **Real numbers with their dates,** read from the files of those runs. What a file doesn't hold is **not recorded**, never filled in.
- **Not runs of the experiments,** so they are in no chart over time.
- **Repeats don't narrow the likely range:** it's worked out for the number of different cases or questions.
- **Results** leads here and back: it shows each case of the lost results agent step by step.

<details>
<summary>Video</summary>

![From the Results page to a recorded test, and back to the list](../media/user-guide/agents-recorded-video.gif)

</details>
