export const conditional = (kind: string) => kind === 'required_if' || kind === 'required_when'
export const triggers = (r: { check: string; arg: string }) =>
  r.check === 'required_when'
    ? r.arg
        .split(/[&!]/)
        .map((t) => t.split('=')[0])
        .filter(Boolean)
    : r.check === 'required_if'
      ? [r.arg.split('=')[0]]
      : []
