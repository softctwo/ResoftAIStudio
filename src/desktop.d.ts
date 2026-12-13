interface Window {
  regpilotConnections?: {
    open: () => Promise<{ ok: boolean; error?: string }>
  }
}
