// Turns recognised speech into checklist items (port of the Python matcher).
'use strict';

const ONES = ('zero one two three four five six seven eight nine ten eleven twelve thirteen ' +
              'fourteen fifteen sixteen seventeen eighteen nineteen').split(' ');
const TENS = { 2: 'twenty', 3: 'thirty', 4: 'forty', 5: 'fifty', 6: 'sixty', 7: 'seventy',
               8: 'eighty', 9: 'ninety' };
const STOP = new Set(['the', 'is', 'a', 'an', 'and', 'of', 'for', 'to', 'with', 'than', 'are', 'on',
                      'in', 'incl', 'using', 'be', 'it', 'its']);

function numWords(n) {
  if (n < 20) return ONES[n];
  if (n < 100) return TENS[Math.floor(n / 10)] + (n % 10 ? ' ' + ONES[n % 10] : '');
  return String(n).split('').map(d => ONES[+d]).join(' ');
}

// lowercase words only; digits spelled out so grammar phrases are speakable
function speechNorm(text) {
  let t = text.toLowerCase().replace(/&/g, ' and ');
  t = t.replace(/(\d+)\.(\d+)/g, (_, a, b) => `${a} point ${b.split('').join(' ')}`);
  t = t.replace(/\d+/g, m => ' ' + numWords(parseInt(m, 10)) + ' ');
  t = t.replace(/[^a-z ]+/g, ' ');
  return t.split(/\s+/).filter(Boolean).join(' ');
}

// full text plus shorter ways of saying it
function speechAliases(text) {
  const parts = [text];
  if (text.includes('(')) {
    parts.push(text.split('(')[0]);
    parts.push(text.split('(').slice(1).join('(').split(')')[0]);
  }
  for (const sep of [',', ' — ', ' - ', ' incl']) {
    if (text.includes(sep)) parts.push(text.split(sep)[0]);
  }
  if (text.includes(' and ') && !text.includes('(')) parts.push(...text.split(' and '));
  const out = [];
  for (const p of parts) {
    const n = speechNorm(p);
    if (n.length >= 3 && !out.includes(n)) out.push(n);    // drop junk like "s" from "(s)"
  }
  return out;
}

function tokens(s) {
  const out = new Set();
  for (const w of s.split(' ')) {
    if (!w) continue;
    const t = w.length > 3 && w.endsWith('s') ? w.slice(0, -1) : w;
    if (!STOP.has(t)) out.add(t);
  }
  return out;
}

// Ratcliff/Obershelp similarity (what Python's difflib uses)
function matchLen(a, b) {
  if (!a || !b) return 0;
  let best = 0, ai = 0, bj = 0;
  for (let i = 0; i < a.length; i++) {
    for (let j = 0; j < b.length; j++) {
      let k = 0;
      while (i + k < a.length && j + k < b.length && a[i + k] === b[j + k]) k++;
      if (k > best) { best = k; ai = i; bj = j; }
    }
  }
  if (!best) return 0;
  return best + matchLen(a.slice(0, ai), b.slice(0, bj)) + matchLen(a.slice(ai + best), b.slice(bj + best));
}
const similar = (a, b) => (2 * matchLen(a, b)) / (a.length + b.length) >= 0.8;

// alias words that were heard, allowing near-misses ("horned" ~ "horn")
function covered(toks, heard) {
  const hs = [...heard];
  return [...toks].filter(t => heard.has(t) || hs.some(h => similar(t, h)));
}

const isSubset = (a, b) => [...a].every(x => b.has(x));

/**
 * aliases: Map(key -> [alias, ...]). Returns the keys the heard words refer to:
 * 1. every item with an alias whose words were all heard (filler words OK, confidence ignored,
 *    several per utterance; an item is dropped if its words are a subset of another match)
 * 2. else the best alias with >= 75% of its words heard
 * 3. else, if the engine was reasonably confident, a short phrase only one item contains
 */
function matchItems(heard, aliases, conf = 100) {
  const words = speechNorm(heard).split(' ').filter(Boolean);
  const plain = tokens(words.join(' '));
  if (!plain.size) return [];
  const h = new Set(plain);
  for (const t of tokens(words.slice(1).map((w, i) => words[i] + w).join(' '))) h.add(t);  // "head lights"

  const full = new Map();
  let best = { score: 0, hit: 0, key: null };
  for (const [key, list] of aliases) {
    for (const a of list) {
      const toks = tokens(a);
      if (!toks.size) continue;
      const hit = covered(toks, h).length;
      if (hit === toks.size && toks.size > (full.get(key)?.size || 0)) full.set(key, toks);
      const score = hit / toks.size;
      if (score >= 0.75 && (score > best.score || (score === best.score && hit > best.hit))) {
        best = { score, hit, key };
      }
    }
  }
  if (full.size) {
    return [...full].filter(([k, t]) =>
      ![...full].some(([k2, t2]) => k2 !== k && t2.size > t.size && isSubset(t, t2))).map(([k]) => k);
  }
  if (best.key !== null) return [best.key];
  if (conf < 20) return [];
  const owners = [...aliases].filter(([, list]) => {
    const all = new Set();
    for (const a of list) for (const t of tokens(a)) all.add(t);
    return covered(plain, all).length === plain.size;
  });
  return owners.length === 1 ? [owners[0][0]] : [];
}
