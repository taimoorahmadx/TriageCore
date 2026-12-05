/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "mock" serves the saved responses in src/mocks; anything else calls the API on :8000. */
  readonly VITE_API_MODE?: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
