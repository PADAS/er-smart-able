const test = require('node:test'); const assert = require('node:assert/strict');
const fs = require('node:fs'); const os = require('node:os'); const path = require('node:path');
const { load } = require('./shim');
const P = load();

const enc = s => Uint8Array.from(Buffer.from(s, 'utf8'));
const FILES = [
  { name: 'datamodel.xml', data: enc('<DataModel xmlns="http://www.smartconservationsoftware.org/xml/1.0/datamodel"/>\n') },
  { name: 'modèle configurable ü.xml', data: enc('<ConfigurableModel name="Patrouille"/>') },
  { name: 'empty.xml', data: new Uint8Array(0) },
];

// reads the zip back from its end record and central directory, as an unzip tool does
function readZip(buf) {
  const b = Buffer.from(buf), eocd = b.length - 22;
  assert.equal(b.readUInt32LE(eocd), 0x06054b50);
  const n = b.readUInt16LE(eocd + 10), cdSize = b.readUInt32LE(eocd + 12), cdAt = b.readUInt32LE(eocd + 16);
  assert.equal(cdAt + cdSize, eocd);
  const out = []; let at = cdAt;
  for (let i = 0; i < n; i++) {
    assert.equal(b.readUInt32LE(at), 0x02014b50);
    const flags = b.readUInt16LE(at + 8), method = b.readUInt16LE(at + 10), crc = b.readUInt32LE(at + 16), size = b.readUInt32LE(at + 24);
    const nameLen = b.readUInt16LE(at + 28), local = b.readUInt32LE(at + 42), name = b.subarray(at + 46, at + 46 + nameLen).toString('utf8');
    assert.equal(b.readUInt32LE(local), 0x04034b50);
    const lNameLen = b.readUInt16LE(local + 26), lExtra = b.readUInt16LE(local + 28);
    assert.equal(b.subarray(local + 30, local + 30 + lNameLen).toString('utf8'), name);
    out.push({ name, flags, method, crc, data: b.subarray(local + 30 + lNameLen + lExtra, local + 30 + lNameLen + lExtra + size) });
    at += 46 + nameLen;
  }
  return out;
}

test('the CRC is the standard CRC-32', () => {
  assert.equal(P.zipCrc32(enc('123456789')), 0xCBF43926);
  assert.equal(P.zipCrc32(new Uint8Array(0)), 0);
});

test('three files, one with a non-ASCII name and one empty, are stored whole under their names', () => {
  const zip = P.zipStore(FILES);
  const tmp = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'zipstore-')), 'model.zip');
  fs.writeFileSync(tmp, zip);
  const entries = readZip(fs.readFileSync(tmp));
  assert.deepEqual(entries.map(e => e.name), FILES.map(f => f.name));
  entries.forEach((e, i) => {
    assert.equal(e.method, 0, 'stored, not compressed');
    assert.equal(e.flags & 0x0800, 0x0800, 'the name is UTF-8');
    assert.deepEqual(Uint8Array.from(e.data), Uint8Array.from(FILES[i].data));
    assert.equal(e.crc, P.zipCrc32(FILES[i].data));
  });
  fs.rmSync(path.dirname(tmp), { recursive: true });
});

test('no files make an empty zip, which is only its end record', () => {
  const zip = P.zipStore([]);
  assert.equal(zip.length, 22); assert.deepEqual(readZip(zip), []);
});

test('more than the limit in all is refused, and so are two files of one name', () => {
  assert.throws(() => P.zipStore([{ name: 'a.xml', data: new Uint8Array(P.ZIP_STORE_LIMIT) }, { name: 'b.xml', data: new Uint8Array(1) }]), e => e.name === 'RangeError');
  assert.throws(() => P.zipStore([{ name: 'a.xml', data: enc('x') }, { name: 'a.xml', data: enc('y') }]));
});
