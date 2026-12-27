# What the admin can do

[User guide](README.md) · Previous: [Charts](charts.md)

The admin uses the same four pages as a patient, but can open every patient's record. There are more pages: [Agents](agents.md), [Limits](#blocked-and-paused-accounts) and the [Help desk](#help-desk). Choose **Sign in as admin** on the
[first page](signing-in.md) to try it.

![Home as the admin, with the patient dropdown at the right of the tabs](../media/user-guide/admin-full.png)

## Choosing a patient

The dropdown at the right end of the tabs says whose record you're looking at. You start on the first patient in the list.

1. Choose the dropdown. The list opens, with a tick beside the current patient.
2. Choose a name, or type part of one in **Search patients** to shorten the list. The page changes at once.

![The patient dropdown at the right end of the tabs, with its open list, outlined](../media/user-guide/admin-dropdown.png)

Your choice stays as you move between Home, Chat, Labs and Charts, so you can follow one patient through all of them.

<details>
<summary>Video</summary>

![Choosing another patient, who stays chosen on the Charts page](../media/user-guide/admin-dropdown-video.gif)

</details>

## Seeing everyone at once

On **Labs**, the dropdown also has **Everyone**, which adds up the messages for all patients. See
[Everyone's messages](labs.md#everyones-messages-admin-only). The other pages are always about one patient, so they don't have it.

![The Labs page with Everyone chosen in the dropdown, outlined](../media/user-guide/admin-everyone.png)

## Blocked and paused accounts

An account may ask the chat 20 questions an hour. Asking more blocks it for 1 hour, then 2, 6 and 24 hours if it soon happens
again. The fifth time, the account is paused until an admin unblocks it. **Limits** lists everyone who is blocked or paused,
the paused ones first: who it is, why, since when, and how long is left.

The same account is counted apart at each address, so a name can show up more than once. The **visitor** code tells them apart.
It stands for the address, which is never shown.

1. Choose **Limits** at the top.
2. Choose **Unblock** beside an account.
3. Check the name, and choose **Yes, unblock**. The account can ask again at once, and its count starts from nothing.

Choose **Refresh** to see the latest list. Because anyone can sign in as the admin in this demo, a blocked visitor can unblock
themselves.

![The Limits page, with one paused and two blocked accounts](../media/user-guide/admin-limits.png)

## Help desk

For the person who answers users. It's there where the [help assistant](help.md) is switched on.

- **Draft a reply:** paste a customer's message, or try one of the made-up ones, and get a draft from this guide. Edit it, then
  say whether you used it or discarded it. **Nothing is ever sent by the app.** Don't paste a real person's message.
- **Do the drafts help:** how many were used, edited or discarded, and how much of their text stayed.
- **What no page answers:** questions that the guide doesn't cover, similar ones together. Write the missing page, or close them.

Because anyone can sign in as the admin in this demo, anyone can see the questions there.

## Everything only the admin has

| Page | What's extra |
|---|---|
| All pages | The patient dropdown |
| [Chat](chat.md#if-youre-the-admin) | Ask about any patient, read everyone's chat history, choose the AI model, and see technical details of an answer |
| [Labs](labs.md#everyones-messages-admin-only) | Everyone's messages together, and links from a message to its patient |
| [Limits](#blocked-and-paused-accounts) | The whole page: who the chat's limit has stopped, and a button to unblock them |
| [Help desk](#help-desk) | The whole page: drafting replies, whether the drafts help, and questions the guide doesn't answer |
| [Agents](agents.md) | The whole page: an AI agent that looks for missing lab results, and how well it does |
| [Guidelines](guidelines.md) | The whole page: questions about public guidelines and Medicare coverage, answered with the passages |
| [Charts](charts.md#open-an-outside-record-admin-only) | Open a patient's growth chart from an outside test site |
