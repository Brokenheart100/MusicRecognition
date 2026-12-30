import type { Annotation, Annotations, Note, NumberedLabel, Numbering, Pitch } from '../../../shared/types/score'

const steps = 'CDEFGAB'
const majorOffsets = [0, 2, 4, 5, 7, 9, 11] as const
const diatonic = (pitch: Pitch) => pitch.octave * 7 + steps.indexOf(pitch.step)
const midi = (pitch: Pitch) => (pitch.octave + 1) * 12 + majorOffsets[steps.indexOf(pitch.step)]! + pitch.alter

// Mirror the domain's Numbering.Convert for the local draft preview.
export function previewNumberedLabel(pitch: Pitch, measure: number, numbering: Numbering): NumberedLabel | null {
  let tonicStep = 28
  let tonicMidi = 60
  if (numbering.mode === 'MovableDo') {
    let key: Numbering['keys'][number] | undefined
    for (const change of numbering.keys) {
      if (change.startMeasure <= measure && (!key || change.startMeasure > key.startMeasure)) key = change
    }
    if (!key) return null
    tonicStep = diatonic(key.tonic)
    tonicMidi = midi(key.tonic)
    if (key.scale === 'NaturalMinor') {
      tonicStep -= 5
      tonicMidi -= 9
    }
  }
  const relative = diatonic(pitch) - tonicStep
  const octaveDots = Math.floor(relative / 7)
  const degree = relative - octaveDots * 7
  const expected = tonicMidi + octaveDots * 12 + majorOffsets[degree]!
  return { degree: degree + 1, alteration: midi(pitch) - expected, octaveDots }
}

export function previewAnnotation(annotation: Annotation, label: NumberedLabel, font?: Annotations['glyphs']): Annotation {
  const degree = String(label.degree)
  const prefix = label.alteration < 0 ? '♭'.repeat(-label.alteration) : '♯'.repeat(label.alteration)
  const text = prefix + degree
  if (text === annotation.text && label.octaveDots === annotation.octaveDots) return annotation

  const size = annotation.fontSize
  const unitsPerEm = font?.unitsPerEm ?? 2048
  const advance = (text: string) => [...text].reduce((width, character) => {
    const glyph = font?.characters[character]
    return width + (glyph ? glyph.advance / unitsPerEm * size : size * .6)
  }, 0)
  const [baselineX, baselineY] = annotation.baselineOffset
  const dotScale = size / 14
  const radius = 1.15 * dotScale
  const gap = 3.5 * dotScale
  const inset = 3 * dotScale
  const padding = 1.5
  const extension = (count: number) => count ? inset + radius + (Math.abs(count) - 1) * gap : 0
  const above = label.octaveDots > 0
  const newTop = padding + (above ? extension(label.octaveDots) : 0)
  const oldTop = padding + (annotation.octaveDots > 0 ? extension(annotation.octaveDots) : 0)
  const textHeight = annotation.height - 2 * padding - extension(annotation.octaveDots)
  const dotX = baselineX + advance(prefix) + advance(degree) / 2
  const dots = Array.from({ length: Math.abs(label.octaveDots) }, (_, index): Annotation['dots'][number] =>
    [dotX, above ? newTop - inset - index * gap : newTop + textHeight + inset + index * gap, radius])
  // Reuse the saved text band and font advances for the preview. The worker
  // measures the new glyphs and fits them against the score when saving.
  return {
    ...annotation,
    ...label,
    degree,
    text,
    baselineOffset: [baselineX, baselineY + newTop - oldTop],
    width: Math.max(baselineX + advance(text) + padding, dots.length ? dotX + radius + padding : 0),
    height: textHeight + extension(label.octaveDots) + 2 * padding,
    dots,
  }
}

// Give a new note a visible label near the clicked anchor until the worker
// measures the font and fits it against the original score.
export function previewAddedAnnotation(note: Note, fontSize: number, layout: Annotations): Annotation {
  const { x, y, width, height } = note.bounds
  const annotation = previewAnnotation({
    noteId: note.id,
    interId: note.interId,
    status: 'placed',
    text: '',
    degree: '',
    alteration: 0,
    octaveDots: 0,
    fontSize,
    width: 3,
    height: fontSize * .75 + 3,
    baselineOffset: [1.5, fontSize * .75 + 1.5],
    dots: [],
    bounds: [x, y, width, height],
    labelBounds: null,
  }, note.label, layout.glyphs)
  const gap = Math.max(2, height / 4)
  const below = y + height + gap
  const top = below + annotation.height <= layout.height - 2 ? below : y - gap - annotation.height
  const labelX = Math.max(2, Math.min(layout.width - annotation.width - 2, x + (width - annotation.width) / 2))
  const labelY = Math.max(2, Math.min(layout.height - annotation.height - 2, top))
  return { ...annotation, labelBounds: [labelX, labelY, labelX + annotation.width, labelY + annotation.height] }
}
