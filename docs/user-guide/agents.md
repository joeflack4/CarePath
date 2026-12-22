# Agents

[User guide](README.md) · Only for [the admin](admin.md)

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

One list, most urgent first: changes that need your approval, cases the agent handed over, unusual lab results, and requests that patients
passed on from the chat.

![The queue, with an unusual result and the words a model wrote about it](../media/user-guide/agents-queue.png)

For an unusual result, the page shows why it was flagged, what a model wrote for the patient, and what the server checked in those words. You
choose: send them, send the standard wording, or close it. Until then the patient hears nothing. To try it, pick a result at the top of
the page and choose **Have the lab send it**.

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
