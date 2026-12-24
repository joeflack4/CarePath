# Chat

[User guide](README.md) · Previous: [Home](home.md) · Next: [Labs](labs.md)

Ask the AI assistant a question in your own words. It answers from the patient's record: recent lab results, growth and visits. Answers are kept short. If one is too long to
finish, it stops after a full sentence and says that it was shortened.

It answers only what belongs in a health record app: see [what you can ask](#what-you-can-ask).

The answers are written by an AI and can be wrong. They aren't medical advice.

![The Chat page as a patient, with a question and its answer](../media/user-guide/chat-full.png)

## Ask a question

1. Type in the **Your Question** box, for example "How have my lab results changed lately?"
2. Choose **Submit**. A timer shows how long the answer is taking.
3. Your question and the answer appear above the box, and the box is ready for the next question.

![The question box and the Submit button, outlined](../media/user-guide/chat-ask.png)

The assistant remembers the chat you're in, so you can go on with "And the one before?", "Why?" or "Explain it more simply":

![A follow-up question and its answer, under the first one](../media/user-guide/chat-follow-up.png)

- It doesn't remember other chats, or a question it refused.
- In a long chat, after about 20 questions, it gets a summary of the oldest messages. A line in the chat, "Earlier messages are summarized for the AI", shows up to where. You still see
  every word, and so does the history.
- One chat holds 30 questions. Near the end the page says how many are left, and then offers a new chat. Each question also counts toward
  [your limit for the hour](#how-many-questions-you-can-ask).

You can look at another tab while you wait. The answer will be there when you come back.

The page waits 45 seconds at most. If a reply got lost on the way, it shows the answer from the history, so nothing is asked twice.

If something goes wrong, a red message says so. Your question is back in the box: change it if you like, or choose **Try again** to send it as it is. If the chat itself is gone, because the demo was restarted, choose **Ask in a new chat**.

You can also start from [Home](home.md#ask-about-this) or [Charts](charts.md): **Ask about this** brings you here with a question
filled in.

<details>
<summary>Video</summary>

![Typing a question, submitting it and reading the answer](../media/user-guide/chat-ask-video.gif)

</details>

## What you can ask

- **Anything about the record:** lab results, growth, visits, the doctors you've seen, booked appointments, conditions, medications, allergies, documents and claims.
- **What a word, a test or a number means,** such as "what does MCV mean?".
- **In your own way:** short, misspelled, in another language, or "explain it like I'm five".

If the record doesn't have the answer, the assistant says so. It gets only the newest three results of each lab test, and the notes of the newest three
visits. When you ask for older ones, it says that it can only see the newest.

It knows nothing about the clinic itself, such as opening hours, parking, the fax number, free appointments or prices, and can't book, order or change anything. Ask
the clinic about those.

Anything else, such as writing code, a story or a role play, always gets the same answer: "I can only help with questions about this health record,
such as lab results, growth, visits and medications. Please ask me about one of those."

![A question that doesn't belong here, with the fixed answer](../media/user-guide/chat-refused.png)

If your question sounds like an emergency, a red box tells you to call your local emergency number. This is a demo, and nobody is watching it.

If a fair question is refused, try it in other words.

## How many questions you can ask

You can ask 20 questions an hour. The hour starts with your first question. Until your 10th, nothing extra shows. From then on, a yellow
box above the question box says how many you've used and how long until the count starts again.

![The counter above the question box: 12 of 20 questions used this hour](../media/user-guide/chat-limit.png)

Asking more than 20 blocks the chat. A red box says how long to wait, and until what time. **Submit** is switched off, what you typed
stays in the box, and you can still read your history. It switches on again by itself when the time is over.

![The box that says the chat is blocked, with Submit switched off](../media/user-guide/chat-blocked.png)

The block is longer each time it happens again soon after: 1 hour, then 2, 6 and 24. After that the chat is **paused**, and only an admin
can switch it on again. In an emergency, don't wait: call 911.

The limit is for the account you're signed in as, on your network, whichever patient the admin picks.

## Start a new chat

Choose **New chat**, above the conversation, to start over. The assistant then no longer has the old questions in mind. They stay in the history.

![The New chat button, outlined](../media/user-guide/chat-new.png)

<details>
<summary>Video</summary>

![Clearing the page with New chat](../media/user-guide/chat-new-video.gif)

</details>

## Look back at earlier chats

1. Choose **History**. A panel opens beside the chat, or over it on a phone. Each chat has one line, with
   the last used first.
2. Choose one to read it again, with every question and answer.
3. Type in the box below it to go on with that chat, or choose **New chat** to start another. **Close** puts the panel away.

![The History button and the panel it opens, outlined](../media/user-guide/chat-history.png)

If there are more than ten, use **Next** and **Previous** at the bottom.

As a patient, your history has the questions asked while signed in as you. Remember that other visitors can sign in as the same
patient and see them, and so can the admin.

<details>
<summary>Video</summary>

![Opening the history, reading an earlier answer and closing the panel](../media/user-guide/chat-history-video.gif)

</details>

## If you're the admin

- The page says who you're asking about, such as "Ask about Mateo Rivera". To ask about someone else, change the
  [patient dropdown](admin.md#choosing-a-patient).
- **History** can show **This patient** or **Everyone**. With Everyone, each chat also says who it was about. You can read what a patient asked, but
  only go on with chats that an admin started.
- **LLM Mode**, next to Submit, chooses which AI model answers. Open it, then choose from the list or type to search it.
  With the keyboard: the arrow keys move, **Enter** chooses and **Escape** closes. **Server default** names its model in
  brackets and is right for almost everyone. **Mock (Testing)** gives an instant ready-made answer without using an AI.
  Patients don't see this menu.
- **Details**, under an answer, has reference numbers, how long the answer took, and which provider ran the AI model. If a question was refused, it says why. You only
  need them to report a problem.

![The Chat page as the admin, asking about Linh Nguyen](../media/user-guide/chat-admin-full.png)

<img src="../media/user-guide/chat-admin-history.png" alt="The choice between This patient and Everyone in the history, outlined" width="360">

![The open LLM Mode menu next to Submit, outlined](../media/user-guide/chat-admin-model.png)

![The opened Details under an answer, outlined](../media/user-guide/chat-admin-details.png)

<details>
<summary>Video</summary>

![Reading everyone's history as the admin and opening the details of an answer](../media/user-guide/chat-admin-video.gif)

</details>
