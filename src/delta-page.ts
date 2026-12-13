import { useEffect, useState } from 'react'
import type { Call } from './deltas'

export function usePage<T>(call: Call, op: string, data: object) {
  const [refresh, reload] = useState(0)
  const query = JSON.stringify(data)
  const [reply, set] = useState<{ query: string; refresh: number; data?: T; error?: string }>()
  useEffect(() => {
    let live = true
    call<T>(op, JSON.parse(query))
      .then((data) => {
        if (live) set({ query, refresh, data })
      })
      .catch((e) => {
        if (live) set({ query, refresh, error: e.message })
      })
    return () => {
      live = false
    }
  }, [call, op, query, refresh])
  const current = reply?.query === query && reply.refresh === refresh ? reply : undefined
  return { value: current?.data, error: current?.error, retry: () => reload((i) => i + 1) }
}
