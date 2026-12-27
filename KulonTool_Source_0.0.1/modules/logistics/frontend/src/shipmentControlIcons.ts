import { h } from 'vue'

// Element Plus accepts icon components for its built-in field controls.
// Use glyphs from the same bundled Iconfont as the dispatch toolbar.
function glyph(code: string) {
  return () => h('span', { class: 'logistics-icon', 'aria-hidden': 'true' }, code)
}

export const SelectArrow = glyph('\uea4e')
export const ClearField = glyph('\ueb99')
export const CalendarIcon = glyph('\ueb27')

