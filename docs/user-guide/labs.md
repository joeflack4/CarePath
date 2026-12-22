# Labs

[User guide](README.md) · Previous: [Chat](chat.md) · Next: [Charts](charts.md)

When a lab finishes a test, it sends the results as a message. This page shows those messages arriving, whether they were
accepted, and why any were turned away. The lab here is made up, like the patients.

To read the results themselves, with ranges and graphs, go to [Lab results on Home](home.md#lab-results).

A patient sees messages about themselves. The admin sees messages about the chosen patient, or about
[everyone](#everyones-messages-admin-only).

![The whole Labs page for Mateo Rivera](../media/user-guide/labs-full.png)

## Send sample messages

Choose **Send sample messages** to see the page at work. A blue note says how many were sent, accepted and rejected, and the
numbers below change within a few seconds. Accepted results go straight into the patient's record, so you'll find them on Home too.

![The Send sample messages button, outlined](../media/user-guide/labs-send.png)

The button is there for the five children, but not for Alice Nguyen, who has no lab messages.

<details>
<summary>Video</summary>

![Sending a sample message and seeing the numbers change](../media/user-guide/labs-send-video.gif)

</details>

## Feed health

The top box sums up how things are going:

![The Feed health numbers, outlined](../media/user-guide/labs-health.png)

- **Messages:** how many have arrived
- **Processed:** accepted, and added to the record
- **Rejected:** turned away because something was wrong with the message
- **Duplicates:** the same message sent twice. The repeat is ignored, so nothing is counted double
- **Average delay:** the time between the lab sending a message and it arriving here
- **Processing:** how long the app took to deal with each message

## Why messages were rejected

This table lists each reason and how often it happened. For example, a result might have a word where a number should be, or be for
a test the app doesn't know. The wording is meant for the people who look after the lab connection. A rejected message never
changes anyone's record.

![The table of reasons for rejected messages, outlined](../media/user-guide/labs-rejected.png)

## Messages per hour

A bar for each hour shows how many messages arrived, with the number rejected and repeated beside it.

![The Messages per hour bars, outlined](../media/user-guide/labs-hours.png)

## Recent messages

The newest messages are at the top, each with the time it arrived and what happened to it: **✓ Processed**, **✕ Rejected** or
**= Duplicate**. **Answer** is the short code sent back to the lab: AA means accepted, and AE and AR mean rejected. **Note** says
what was wrong, if anything.

![The recent messages, with a rejected one outlined](../media/user-guide/labs-recent.png)

## Everyone's messages (admin only)

On this page the admin's patient dropdown has one more choice at the top: **Everyone**. It adds up all patients' messages, including
rejected ones that didn't say who they were about.

![The Labs page as the admin, showing everyone's messages](../media/user-guide/labs-everyone-full.png)

- **Recent messages** gets a **Patient** column. Choose a record number to open that patient's Home page.
- **Send sample messages** sends a mix of five: a result, its correction, a repeat, a result for another patient, and a faulty one.
  Four are accepted and one is rejected, so you can see every kind.

![The Patient column in the recent messages, with one record number outlined](../media/user-guide/labs-everyone-patient.png)

<details>
<summary>Video: opening a patient from a message</summary>

![Choosing Everyone, then opening a patient from the recent messages](../media/user-guide/labs-everyone-video.gif)

</details>

<details>
<summary>Video: sending the five sample messages</summary>

![Sending the mix of five sample messages](../media/user-guide/labs-send-everyone-video.gif)

</details>
