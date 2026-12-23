export type PollToken = {
  pollToken: number;
  userToken: number;
  jobId: string;
};

export function createLookupTracker() {
  let userSeq = 0;
  let pollSeq = 0;
  let selectedId = "";

  return {
    get selectedId() {
      return selectedId;
    },
    select(jobId: string) {
      userSeq += 1;
      pollSeq += 1;
      selectedId = jobId;
    },
    beginClick() {
      userSeq += 1;
      return userSeq;
    },
    shouldApplyClick(token: number) {
      return token === userSeq;
    },
    beginPoll(jobId: string): PollToken {
      pollSeq += 1;
      return { pollToken: pollSeq, userToken: userSeq, jobId };
    },
    shouldApplyPoll(token: PollToken) {
      return (
        token.pollToken === pollSeq &&
        token.userToken === userSeq &&
        token.jobId === selectedId
      );
    },
  };
}
