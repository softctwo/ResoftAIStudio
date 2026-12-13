// Migrate bookmarked URLs before loading the delivery application or requesting project state.
function legacy() {
  if (location.hash !== '#references') return false
  location.replace('/references.html')
  return true
}
if (!legacy()) {
  window.addEventListener('hashchange', legacy)
  void import('./main')
}
