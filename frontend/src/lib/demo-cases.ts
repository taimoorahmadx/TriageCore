// The rehearsed demo cases from docs/demo_cases.md (task S7). The New run forms list them first so
// the presenter can find them quickly. Identifiers only: expected results are never shown before a run.

export const DEMO_QA = [
  { app: "react", step: "add_first", operator: "rename" },
  { app: "react", step: "add_first", operator: "rename_throw" },
];

export const DEMO_CI_CASES = [
  "bump-17f2bcaaba4805b218743f575919360c5aec5da4",
  "fastapi-fastapi-40113062409",
];

export const DEMO_HEALER_RUNS = ["react__add_first__rename_persist_fail", "react__add_first__rename"];
