# Chat

[User guide](README.md) · Previous: [Home](home.md) · Next: [Labs](labs.md)

Ask the AI assistant a question in your own words. It answers from the patient's record: recent lab results, growth and visits. Answers are kept short. If one is too long to
finish, it stops after a full sentence and says that it was shortened.

The answers are written by an AI and can be wrong. They aren't medical advice.

![The Chat page as a patient, with a question and its answer](../media/user-guide/chat-full.png)

## Ask a question

1. Type in the **Your Question** box, for example "How have my lab results changed lately?"
2. Choose **Submit**. A timer shows how long the answer is taking.
3. Your question and the answer appear below the box.

![The question box and the Submit button, outlined](../media/user-guide/chat-ask.png)

Each question stands on its own: the assistant doesn't remember the one before. So ask "Is my potassium normal now?" and not
"And now?"

You can look at another tab while you wait. The answer will be there when you come back.

If something goes wrong, a red message says so. Choose **Try again** to get your question back, ready to send.

You can also start from [Home](home.md#ask-about-this) or [Charts](charts.md): **Ask about this** brings you here with a question
filled in.

<details>
<summary>Video</summary>

![Typing a question, submitting it and reading the answer](../media/user-guide/chat-ask-video.gif)

</details>

## Start a new chat

Choose **New chat**, above the question box, to clear the page. The old question and answer stay in the history.

![The New chat button, outlined](../media/user-guide/chat-new.png)

<details>
<summary>Video</summary>

![Clearing the page with New chat](../media/user-guide/chat-new-video.gif)

</details>

## Look back at earlier questions

1. Choose **History**. A panel opens beside the chat, or over it on a phone. The newest questions are first.
2. Choose one to read the whole question and answer again, with its date.
3. Choose **New chat** to go back to asking, or **Close** to put the panel away.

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
- **History** can show **This patient** or **Everyone**. With Everyone, each question also says who it was about.
- **LLM Mode**, next to Submit, chooses which AI model answers. Open it, then choose from the list or type to search it.
  With the keyboard: the arrow keys move, **Enter** chooses and **Escape** closes. **Server default** names its model in
  brackets and is right for almost everyone. **Mock (Testing)** gives an instant ready-made answer without using an AI.
  Patients don't see this menu.
- **Details**, under an answer, has reference numbers and how long the answer took. You only need them to report a problem.

![The Chat page as the admin, asking about Linh Nguyen](../media/user-guide/chat-admin-full.png)

<img src="../media/user-guide/chat-admin-history.png" alt="The choice between This patient and Everyone in the history, outlined" width="360">

![The open LLM Mode menu next to Submit, outlined](../media/user-guide/chat-admin-model.png)

![The opened Details under an answer, outlined](../media/user-guide/chat-admin-details.png)

<details>
<summary>Video</summary>

![Reading everyone's history as the admin and opening the details of an answer](../media/user-guide/chat-admin-video.gif)

</details>
