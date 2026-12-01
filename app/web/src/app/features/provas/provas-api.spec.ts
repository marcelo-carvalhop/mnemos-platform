import { describe, expect, it } from 'vitest';
import { blocks, clean, daysText } from './provas-api';

describe('texto das questões', () => {
  it('separa parágrafos e imagens', () => {
    const out = blocks('Um texto.\n\n![](/media/enem/2023/q/1.png)\n\nOutro texto.');
    expect(out).toEqual([
      { kind: 'p', text: 'Um texto.' },
      { kind: 'img', src: '/media/enem/2023/q/1.png' },
      { kind: 'p', text: 'Outro texto.' },
    ]);
  });

  it('tira ênfase e escapes do markdown', () => {
    expect(clean('\\[...\\]')).toBe('[...]');
    expect(clean('_Tease me_, tease me outra vez')).toBe('Tease me, tease me outra vez');
    expect(clean('**Atenção**: *leia* o texto')).toBe('Atenção: leia o texto');
  });

  it('preserva sublinhados no meio das palavras', () => {
    expect(clean('arquivo_final.pdf')).toBe('arquivo_final.pdf');
  });

  it('resume os dias de estudo', () => {
    expect(daysText([0, 1, 2, 3, 4])).toBe('seg a sex');
    expect(daysText([5, 6])).toBe('sáb, dom');
  });
});
