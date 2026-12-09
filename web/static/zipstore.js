// A .zip of stored (uncompressed) entries, built in memory: the upload dialog packs data model XML files
// into one with it. No browser API, so Node can test it (tests/js). Top-level names are function
// declarations or var, never const/let, so the test shim can reach them. Loads before app.js.
//
// zipStore([{name, data: Uint8Array}]) -> Uint8Array. Names are written as given, in UTF-8 with the
// language-encoding flag (bit 11). No ZIP64: more than ZIP_STORE_LIMIT bytes in all is refused.
var ZIP_STORE_LIMIT = 100e6;

var _ZIP_CRC_TABLE = (function () {
  var table = new Uint32Array(256);
  for (var n = 0; n < 256; n++) {
    var c = n;
    for (var k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1;
    table[n] = c >>> 0;
  }
  return table;
})();

// the standard CRC-32 (polynomial 0xEDB88320), as zip and gzip use it
function zipCrc32(bytes) {
  var c = 0xFFFFFFFF;
  for (var i = 0; i < bytes.length; i++) c = _ZIP_CRC_TABLE[(c ^ bytes[i]) & 0xFF] ^ (c >>> 8);
  return (c ^ 0xFFFFFFFF) >>> 0;
}

// UTF-8 bytes of a string, by hand: a bare script context (the test shim's) has no text encoder
function zipUtf8(s) {
  var out = [];
  for (var i = 0; i < s.length; i++) {
    var cp = s.codePointAt(i);
    if (cp > 0xFFFF) i++;   // the second half of a surrogate pair
    if (cp < 0x80) out.push(cp);
    else if (cp < 0x800) out.push(0xC0 | cp >> 6, 0x80 | cp & 63);
    else if (cp < 0x10000) out.push(0xE0 | cp >> 12, 0x80 | cp >> 6 & 63, 0x80 | cp & 63);
    else out.push(0xF0 | cp >> 18, 0x80 | cp >> 12 & 63, 0x80 | cp >> 6 & 63, 0x80 | cp & 63);
  }
  return Uint8Array.from(out);
}

function zipStore(files, when) {
  var total = 0, seen = {};
  files.forEach(function (f) {
    if (!f.name || seen['$' + f.name]) throw new Error('zipStore: every file needs a name of its own');
    seen['$' + f.name] = true;
    total += f.data.length;
  });
  if (total > ZIP_STORE_LIMIT) throw new RangeError('zipStore: more than ' + ZIP_STORE_LIMIT + ' bytes');
  if (files.length > 0xFFFF) throw new RangeError('zipStore: more than 65535 files');
  var d = when || new Date();   // MS-DOS time and date, local, as zip tools write them
  var dosTime = d.getHours() << 11 | d.getMinutes() << 5 | Math.floor(d.getSeconds() / 2);
  var dosDate = Math.max(0, d.getFullYear() - 1980) << 9 | (d.getMonth() + 1) << 5 | d.getDate();
  var entries = files.map(function (f) { return { name: zipUtf8(f.name), data: f.data, crc: zipCrc32(f.data) }; });
  var size = 22;
  entries.forEach(function (e) { size += 30 + 46 + 2 * e.name.length + e.data.length; });
  var out = new Uint8Array(size), view = new DataView(out.buffer), at = 0;
  var u16 = function (v) { view.setUint16(at, v, true); at += 2; };
  var u32 = function (v) { view.setUint32(at, v >>> 0, true); at += 4; };
  var bytes = function (b) { out.set(b, at); at += b.length; };
  // the fields a local header and its central directory entry share, from "version needed" to the name's length
  var common = function (e) { u16(20); u16(0x0800); u16(0); u16(dosTime); u16(dosDate); u32(e.crc); u32(e.data.length); u32(e.data.length); u16(e.name.length); };
  entries.forEach(function (e) {
    e.offset = at;
    u32(0x04034B50); common(e); u16(0); bytes(e.name); bytes(e.data);
  });
  var cdStart = at;
  entries.forEach(function (e) {
    u32(0x02014B50); u16(20); common(e); u16(0); u16(0); u16(0); u16(0); u32(0); u32(e.offset); bytes(e.name);
  });
  var cdSize = at - cdStart;
  u32(0x06054B50); u16(0); u16(0); u16(entries.length); u16(entries.length); u32(cdSize); u32(cdStart); u16(0);
  return out;
}
