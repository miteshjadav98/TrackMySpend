/** Extract transaction tables locally. Only the resulting CSV enters the import API. */
export class StatementError extends Error {}

type TextRun = { x: number; y: number; width: number; text: string };
type Role = "date" | "description" | "reference" | "value" | "debit" | "credit" | "amount" | "balance";
type Columns = Partial<Record<Role, number>>;
type Transaction = { date: string; description: string; reference: string; debit: string; credit: string; balance?: bigint };

const unsupported = "Could not verify this PDF table. Try a bank export with Date, Narration and separate withdrawal and deposit columns, or use CSV or Excel.";
const datePattern = /^(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[./ -](?:\d{1,2}|[a-z]{3,9})[./ -](?:\d{4}|\d{2}))/i;
const amountPattern = /^(?:\d+|\d{1,3}(?:,\d{2})*,\d{3}|\d{1,3}(?:,\d{3})+)(?:\.\d{1,2})?$/;
const labels: [Role, RegExp][] = [
  ["value", /^value\b/], ["date", /^(?:(?:txn|transaction|posting) )?date$/],
  ["description", /^(?:narration|description|particulars|remarks|details)$/],
  ["reference", /^(?:chq|cheque|ref|reference|utr)\b/],
  ["debit", /^(?:debit|withdrawals?|dr)\b/], ["credit", /^(?:credit|deposits?|cr)\b/],
  ["balance", /^(?:closing |running )?(?:balance|bal)$/], ["amount", /^(?:amount|amt)$/],
];

function lines(runs: TextRun[]): TextRun[][] {
  const result: TextRun[][] = [];
  for (const run of runs.sort((a, b) => b.y - a.y)) {
    const last = result.at(-1);
    if (!last || Math.abs(last[0].y - run.y) > 2) result.push([run]);
    else last.push(run);
  }
  return result.map(line => line.sort((a, b) => a.x - b.x));
}

function header(line: TextRun[]): Columns | undefined {
  const columns: Columns = {};
  for (const run of line) {
    const label = run.text.toLowerCase().replace(/[^a-z]+/g, " ").trim();
    const role = labels.find(([, pattern]) => pattern.test(label))?.[0];
    if (role && columns[role] === undefined) columns[role] = run.x + run.width / 2;
  }
  if (columns.date === undefined || columns.description === undefined) return;
  if (columns.debit !== undefined && columns.credit !== undefined) delete columns.amount;
  else if (columns.amount === undefined || columns.debit !== undefined || columns.credit !== undefined) return;
  return columns;
}

// The narration often starts immediately beside the date and wraps across lines.
// Use only monetary headings to distinguish right-aligned amounts from the balance.
function cellsFor(line: TextRun[], columns: Columns) {
  const cells: Partial<Record<Role, string>> = {};
  const left = columns.date!;
  const description = columns.description!;
  const money = (["debit", "credit", "amount", "balance"] as const)
    .filter(role => columns[role] !== undefined);
  const beforeMoney = columns.value ?? columns.reference ?? description;
  const moneyStart = (beforeMoney + Math.min(...money.map(role => columns[role]!))) / 2;
  for (const run of line) {
    const x = run.x + run.width / 2;
    let role: Role = "description";
    if (x >= moneyStart) {
      role = money.reduce((best, key) =>
        Math.abs(x - columns[key]!) < Math.abs(x - columns[best]!) ? key : best);
    } else if (columns.value !== undefined && x >= ((columns.reference ?? description) + columns.value) / 2) {
      role = "value";
    } else if (columns.reference !== undefined && x >= (description + columns.reference) / 2) {
      role = "reference";
    } else if (run === line[0] && run.x <= left + (description - left) * 0.2) {
      const date = run.text.match(datePattern)?.[0];
      if (date) {
        cells.date = date;
        const rest = run.text.slice(date.length).trim();
        if (rest) cells.description = rest;
        continue;
      }
    }
    cells[role] = [cells[role], run.text].filter(Boolean).join(" ");
  }
  return cells;
}

function moneyText(value = "") {
  const text = value.replace(/^(?:₹|INR|Rs\.?)\s*/i, "").trim();
  if (!text || text === "-" || /^0+(?:\.0+)?$/.test(text)) return "";
  if (!amountPattern.test(text)) throw new StatementError(unsupported);
  return text;
}

// Use exact hundredths for this consistency check only. The import service still
// validates amounts and applies the chosen account's currency and date rules.
function hundredths(value: string) {
  const [whole, fraction = ""] = value.replaceAll(",", "").split(".");
  return BigInt(whole + fraction.padEnd(2, "0"));
}

function closingBalance(text: string) {
  const value = text.replace(/^(?:₹|INR|Rs\.?)\s*/i, "").replace(/^-|\s*(?:dr|cr)\.?$/gi, "").trim();
  if (!amountPattern.test(value)) throw new StatementError(unsupported);
  const balance = hundredths(value);
  return /^-|dr\.?$/i.test(text) ? -balance : balance;
}

function verifyBalances(rows: Transaction[]) {
  // Banks export both oldest-first and newest-first. Require one consistent
  // direction across the whole statement, including page boundaries.
  let forward = true;
  let reverse = true;
  const delta = (row: Transaction) => hundredths(row.credit || "0") - hundredths(row.debit || "0");
  for (let index = 1; index < rows.length; index++) {
    const prev = rows[index - 1];
    const next = rows[index];
    if (prev.balance === undefined || next.balance === undefined) continue;
    forward &&= next.balance - prev.balance === delta(next);
    reverse &&= prev.balance - next.balance === delta(prev);
    if (!forward && !reverse) {
      throw new StatementError("These amounts do not match the PDF running balances. Try an unfiltered statement, CSV or Excel.");
    }
  }
}

function readPage(runs: TextRun[], rows: Transaction[], previous?: Columns) {
  const page = lines(runs);
  const first = page.findIndex(line => header(line));
  let columns = first < 0 ? previous : undefined;
  let current: Transaction | undefined;
  for (const line of page.slice(Math.max(0, first))) {
    const headings = header(line);
    if (headings) {
      columns = headings;
      current = undefined;
      continue;
    }
    if (!columns) continue;
    const cells = cellsFor(line, columns);
    if (!cells.date) {
      const text = line.map(run => run.text).join(" ");
      if (/^(?:statement summary|end of statement)\b/i.test(text)) break;
      if (/^(?:opening balance|closing balance|page\b|total\b|\*{3})/i.test(text)) {
        current = undefined;
        continue;
      }
      if (cells.debit || cells.credit || cells.amount || cells.value) {
        if (line.some(run => datePattern.test(run.text) || amountPattern.test(run.text))) {
          throw new StatementError(unsupported);
        }
        current = undefined;
        continue;
      }
      if (current && cells.description && !cells.balance && !cells.reference && line[0].x > columns.date!) {
        current.description = (current.description + " " + cells.description).trim();
      }
      continue;
    }
    let debit = moneyText(cells.debit);
    let credit = moneyText(cells.credit);
    if (columns.amount !== undefined) {
      const amount = cells.amount ?? "";
      const out = /^(?:-|\()|(?:dr\.?|-|\))$/i.test(amount);
      const incoming = /^\+|cr\.?$/i.test(amount);
      if (out === incoming) throw new StatementError("This PDF needs a clear debit or credit sign on every amount. Try CSV or Excel.");
      const value = moneyText(amount.replace(/^[-+(]|(?:dr\.?|cr\.?|-|\))$/gi, "").trim());
      if (out) debit = value;
      else credit = value;
    }
    if (Boolean(debit) === Boolean(credit) || (columns.balance !== undefined && !cells.balance)) {
      throw new StatementError(unsupported);
    }
    current = { date: cells.date, description: cells.description ?? "", reference: cells.reference ?? "", debit, credit };
    if (cells.balance) current.balance = closingBalance(cells.balance);
    rows.push(current);
    if (rows.length > 5000) throw new StatementError("Choose a shorter statement with at most 5,000 rows.");
  }
  if (!columns) throw new StatementError(unsupported);
  return columns;
}

export async function statementCsv(file: File, password: string, signal: AbortSignal) {
  if (file.size > 5 * 1024 * 1024) throw new StatementError("Choose a PDF up to 5 MB.");
  const pdf = await import("pdfjs-dist");
  pdf.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url).toString();
  const data = new Uint8Array(await file.arrayBuffer());
  signal.throwIfAborted();
  const task = pdf.getDocument({
    data, password: password || undefined,
    disableFontFace: true, useWorkerFetch: false, stopAtErrors: true,
  });
  const cancel = () => { void task.destroy(); };
  signal.addEventListener("abort", cancel, { once: true });
  try {
    const document = await task.promise;
    if (document.numPages > 300) throw new StatementError("Choose a statement with at most 300 pages.");
    const rows: Transaction[] = [];
    let columns: Columns | undefined;
    for (let index = 1; index <= document.numPages; index++) {
      signal.throwIfAborted();
      const page = await document.getPage(index);
      const { items } = await page.getTextContent();
      if (items.length > 30000) throw new StatementError(unsupported);
      const runs = items.flatMap(item => "str" in item && item.str.trim() ? [{
        x: item.transform[4], y: item.transform[5], width: item.width, text: item.str.trim(),
      }] : []);
      if (!runs.length) throw new StatementError("This PDF has a page without readable text. Scanned images need a text PDF, CSV or Excel export.");
      columns = readPage(runs, rows, columns);
      page.cleanup();
    }
    if (!rows.length) throw new StatementError(unsupported);
    verifyBalances(rows);
    const csv = ["Date,Description,Reference,Debit,Credit", ...rows.map(row =>
      [row.date, row.description, row.reference, row.debit, row.credit]
        .map(value => '"' + value.replaceAll('"', '""') + '"').join(","))].join("\r\n");
    return new File([csv], "statement.pdf.csv", { type: "text/csv" });
  } catch (error) {
    if (error instanceof StatementError) throw error;
    if (error instanceof Error && error.name === "PasswordException") {
      throw new StatementError("Enter the correct PDF password to open this statement.");
    }
    throw new StatementError("Could not open this PDF. Download it again or use CSV or Excel.");
  } finally {
    signal.removeEventListener("abort", cancel);
    await task.destroy();
  }
}
