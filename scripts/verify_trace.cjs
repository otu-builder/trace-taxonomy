// Uses the pinned Trace consumer validators; no iOS/native runtime or writes.
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const Module = require('node:module');
const [builder, artifact, descriptor] = process.argv.slice(2);
const ts = require(path.join(path.resolve(builder), 'node_modules/typescript'));
require.extensions['.ts'] = (module, filename) => module._compile(ts.transpileModule(fs.readFileSync(filename, 'utf8'), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 },
}).outputText, filename);
const original = Module._load;
Module._load = function (name, ...rest) {
  if (name === 'expo-crypto') return { CryptoDigestAlgorithm: { SHA256: 'SHA-256' },
    digestStringAsync: async (_, text) => crypto.createHash('sha256').update(text).digest('hex') };
  return original.call(this, name, ...rest);
};
(async () => {
  const { parseTaxonPackDescriptor } = require(path.join(path.resolve(builder), 'src/services/taxonPackDescriptor.ts'));
  const { verifyTaxonPackArtifact } = require(path.join(path.resolve(builder), 'src/services/taxonPackVerification.ts'));
  const d = parseTaxonPackDescriptor(fs.readFileSync(descriptor, 'utf8'));
  const pack = await verifyTaxonPackArtifact(d, fs.readFileSync(artifact, 'utf8'));
  const { fingerprintTaxonPackRelease } = require(path.join(path.resolve(builder), 'src/services/taxonPackFingerprint.ts'));
  const { DatabaseSync } = require('node:sqlite');
  const vm = require('node:vm');
  const assert = require('node:assert/strict');
  const source = fs.readFileSync(path.join(path.resolve(builder), 'src/db/database.ts'), 'utf8');
  const parsed = ts.createSourceFile('database.ts', source, ts.ScriptTarget.Latest, true);
  const names = new Set(['getTaxonPackCoverage', 'getTaxonPackTaxonCount', 'validateTaxonPackInstall',
    'installPublishedTaxonPack', 'writeTaxonPackImpl', 'verifyInstalledTaxonPack', 'packFromRow', 'readTaxonPack', 'TaxonPackInstallError']);
  const nodes = parsed.statements.filter(n => (ts.isFunctionDeclaration(n) || ts.isClassDeclaration(n)) && names.has(n.name?.text));
  assert.equal(nodes.length, names.size, 'Pinned installation contract changed');
  const db = new DatabaseSync(':memory:');
  for (const table of ['taxon_packs', 'taxon_pack_coverage', 'taxon_pack_taxa']) {
    const sql = source.match(new RegExp('CREATE TABLE IF NOT EXISTS ' + table + ' \\([\\s\\S]*?\\n    \\);'));
    assert.ok(sql, 'Pinned schema contract changed'); db.exec(sql[0]);
  }
  let failInsert = false;
  const connection = {
    getFirstAsync: async (sql, ...args) => db.prepare(sql).get(...args) ?? null,
    getAllAsync: async (sql, ...args) => db.prepare(sql).all(...args),
    runAsync: async (sql, ...args) => {
      if (failInsert && sql.includes('INSERT INTO taxon_pack_taxa')) { failInsert = false; throw Error('Injected SQLite failure'); }
      return db.prepare(sql).run(...args);
    },
    withExclusiveTransactionAsync: async consume => {
      db.exec('BEGIN'); try { await consume(connection); db.exec('COMMIT'); }
      catch (error) { db.exec('ROLLBACK'); throw error; }
    },
  };
  const context = { exports: {}, getDb: async () => connection, coordinateDatabaseWrite: fn => fn, Error };
  const code = nodes.map(n => n.getText(parsed)).join('\n') +
    '\nconst writeTaxonPack = coordinateDatabaseWrite(writeTaxonPackImpl); globalThis.install = installPublishedTaxonPack;';
  vm.runInNewContext(ts.transpileModule(code, { compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022 } }).outputText, context);
  try {
    const older = { ...pack, version: pack.version - 1 };
    assert.ok(older.version > 0);
    await context.install(older, 'v1:' + '1'.repeat(64));
    const fingerprint = await fingerprintTaxonPackRelease(d);
    assert.equal((await context.install(pack, fingerprint)).status, 'installed');
    assert.equal((await context.install(pack, fingerprint)).status, 'already_installed');
    await assert.rejects(context.install(pack, 'v1:' + '2'.repeat(64)));
    assert.equal(db.prepare('SELECT COUNT(*) AS n FROM taxon_pack_taxa WHERE pack_version=?').get(pack.version).n, pack.taxa.length);
    for (const taxon of pack.taxa) {
      const row = db.prepare('SELECT * FROM taxon_pack_taxa WHERE pack_id=? AND pack_version=? AND taxon_id=?').get(pack.id, pack.version, taxon.taxonId);
      assert.equal(row.scientific_name, taxon.scientificName); assert.equal(row.parent_taxon_id, taxon.parentTaxonId);
    }
    failInsert = true;
    await assert.rejects(context.install({ ...pack, version: pack.version + 1 }, 'v1:' + '3'.repeat(64)));
    assert.equal(db.prepare('SELECT COUNT(*) AS n FROM taxon_packs WHERE version=?').get(pack.version + 1).n, 0);
    assert.equal(db.prepare('SELECT COUNT(*) AS n FROM taxon_packs').get().n, 2);
    console.log('Pinned Trace SQLite installer, readback, old-version preservation and rollback: PASS');
  } finally { db.close(); }
  console.log('Pinned Trace JSON descriptor/artifact compatibility: PASS');
})().catch(() => { console.error('Trace consumer validation failed'); process.exitCode = 1; });
