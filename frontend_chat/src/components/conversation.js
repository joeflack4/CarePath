// One shape for a question and its answer, whether it was just asked or comes from the history.

export function turnFromResponse(question, response) {
  return {
    question,
    text: response.response,
    notice: response.notice,
    refused: response.refused,
    reason: response.reason,
    provider: response.provider,
    model: response.model,
    promptVersion: response.prompt_version,
    traceId: response.trace_id,
    llmMode: response.llm_mode,
    inferenceMs: response.inference_time_ms,
    notKept: response.turn === null, // The history couldn't take it, so the assistant won't know it next time
  };
}

/** Every question of a saved conversation with its answer, oldest first */
export function turnsFromLog(log) {
  const turns = [];
  for (const message of log.messages || []) {
    if (message.role === 'user') turns.push({ question: message.content, text: 'No response', traceId: log.trace_id });
    else if (turns.length) {
      Object.assign(turns.at(-1), {
        text: message.content,
        notice: message.notice,
        refused: message.refused,
        reason: message.reason,
        provider: message.provider,
        model: message.model,
        promptVersion: message.prompt_version,
        traceId: message.trace_id || log.trace_id,
        llmMode: message.model_name,
        inferenceMs: message.latency_ms,
      });
    }
  }
  return turns;
}

/** How many of the oldest questions of a saved conversation the assistant gets only as a summary */
export const summarizedIn = (log) => log.notes?.questions || 0;
