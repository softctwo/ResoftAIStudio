/** Exercise the generated query over the actual PostgreSQL catalogs in an in-memory WASM instance. */
const { PGlite } = require('@electric-sql/pglite')
const { execFileSync } = require('node:child_process')
const assert = require('node:assert/strict')

async function main() {
  const db = new PGlite()
  try {
    await db.exec(
      "CREATE SCHEMA ods; CREATE TABLE ods.ledger (acct_no varchar(32),gone bigint,balance_fen numeric(18,2),biz_date date,PRIMARY KEY(acct_no,biz_date)); ALTER TABLE ods.ledger DROP COLUMN gone; CREATE TABLE public.ledger (not_allowed int);CREATE TABLE ods.other(not_requested bigint); COMMENT ON COLUMN ods.ledger.balance_fen IS '金额字段';INSERT INTO ods.ledger VALUES('PRIVATE_TRANSACTION',200.22,'2026-12-03');",
    )
    const code =
      "from server import collection_sql as q;print(q.generate('RP'+'0'*32,'postgres','ods',['ledger'],COMMENTS))"
    for (const comments of [false, true]) {
      const sql = execFileSync('python3', ['-c', code.replace('COMMENTS', comments ? 'True' : 'False')], {
        encoding: 'utf-8',
      })
      await db.exec('BEGIN READ ONLY;')
      const result = await db.query(sql)
      await db.exec('ROLLBACK;')
      const rows = result.rows
      assert.deepEqual(
        rows.map((x) => [
          x.db_schema,
          x.table_name,
          x.column_name,
          x.data_type,
          x.is_nullable,
          x.is_pk,
          Number(x.field_count),
        ]),
        [
          ['ods', 'ledger', 'acct_no', 'character varying(32)', 'N', 'Y', 3],
          ['ods', 'ledger', 'balance_fen', 'numeric(18,2)', 'Y', 'N', 3],
          ['ods', 'ledger', 'biz_date', 'date', 'N', 'Y', 3],
        ],
      )
      assert.equal(rows[1].column_note, comments ? '金额字段' : undefined)
      assert(!JSON.stringify(rows).includes('PRIVATE_TRANSACTION'))
      assert(!sql.includes('PRIVATE_TRANSACTION'))
      assert.equal(rows[0].task_id, 'RP' + '0'.repeat(32))
    }
    console.log(
      'Passed read-only PostgreSQL metadata query with PGlite',
      (await db.query('SHOW server_version')).rows[0].server_version,
    )
  } finally {
    await db.close()
  }
}
main().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
