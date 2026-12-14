export const compound = (kind: string) => kind === 'required_when' || kind === 'blank_when'
export const conditional = (kind: string) => kind === 'required_if' || compound(kind)
export const triggers = (r: { check: string; arg: string }) =>
  compound(r.check)
    ? r.arg
        .split(/[&!]/)
        .map((t) => t.split('=')[0])
        .filter(Boolean)
    : r.check === 'required_if'
      ? [r.arg.split('=')[0]]
      : []
