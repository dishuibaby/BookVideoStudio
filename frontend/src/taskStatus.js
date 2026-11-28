const ACTIVE_TASK_STATES = ['queued', 'running', 'cancelling'];

export function isActiveTaskStatus(status) {
  return ACTIVE_TASK_STATES.includes(status);
}

export function isActiveTaskListStatus(value) {
  const status = String(value || '').toLowerCase();
  return status === 'pending' || isActiveTaskStatus(status);
}

export function getTaskOutcome(value) {
  switch (String(value || '').toLowerCase()) {
    case 'done':
    case 'completed':
    case 'success':
    case 'succeeded':
      return 'succeeded';
    case 'error':
    case 'failed':
      return 'failed';
    case 'canceled':
    case 'cancelled':
      return 'cancelled';
    case 'interrupted':
      return 'interrupted';
    default:
      return undefined;
  }
}
