import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import test from "node:test";

const mcp = createRequire(new URL("../packages/mcp/package.json", import.meta.url));
const client = createRequire(mcp.resolve("@modelcontextprotocol/client/stdio"));
const escape = client("cross-spawn/lib/util/escape");
const web = createRequire(new URL("../apps/web/package.json", import.meta.url));
const astro = createRequire(web.resolve("astro/package.json"));
const svgo = createRequire(astro.resolve("svgo"));
const select = createRequire(svgo.resolve("css-select"));

test("MCP test client preserves Windows backslashes before quotes and at argument end", () => {
  assert.equal(escape.argument("report"), '^"report^"');
  for (const n of [2, 1, 3, 8]) {
    const run = "\\".repeat(n);
    const doubled = run.repeat(2);
    assert.equal(escape.argument("a" + run + "b"), '^"a' + run + 'b^"');
    assert.equal(escape.argument("a" + run + '"b'), '^"a' + doubled + '\\^"b^"');
    assert.equal(escape.argument("a" + run), '^"a' + doubled + '^"');
    assert.equal(escape.batchArgument("a" + run + '"b'), '"a' + doubled + '""b"');
    assert.equal(escape.batchArgument("a" + run), '"a' + doubled + '"');
  }
});

test("Windows command and batch argument helpers reject line breaks", () => {
  for (const fn of [escape.argument, escape.batchArgument, escape.command, escape.batchCommand]) {
    for (const separator of ["\n", "\r"]) assert.throws(() => fn("a" + separator + "b"), TypeError);
  }
});

for (const [name, load] of [["svgo", svgo], ["css-select", select]]) {
  const { parse, stringify } = load("css-what");
  test(name + " preserves escaped CSS delimiters and ordinary SVG selectors", () => {
    const simple = 'svg > path.icon';
    assert.deepEqual(parse(stringify(parse(simple))), parse(simple));
    assert.throws(() => parse("a{b"));
    assert.equal(stringify(parse("a\\{b")), "a\\{b");
  });

  test(name + " parses and serializes nested selectors without recursive overflow", () => {
    const depth = 6000;
    const selector = ":is(".repeat(depth) + "path" + ")".repeat(depth);
    let tree = parse("path");
    for (let i = 0; i < depth; i++) tree = [[{ type: "pseudo", name: "is", data: tree }]];
    assert.equal(stringify(tree), selector);
    assert.equal(stringify(parse(selector)), selector);
  });
}

test("Astro's SVG optimizer resolves patched domutils through css-select", () => {
  const entry = select.resolve("domutils");
  const { version } = JSON.parse(readFileSync(join(dirname(entry), "../package.json"), "utf8"));
  const [major, minor] = version.split(".").map(Number);
  assert.ok(major > 4 || (major === 4 && minor >= 1), `Unexpected domutils version: ${version}`);
});

test("Astro's SVG optimizer still matches style selectors and preserves the fill", () => {
  const { optimize } = astro("svgo");
  const { data } = optimize('<svg xmlns="http://www.w3.org/2000/svg"><style>.icon{fill:red}</style><path class="icon" d="M0 0h8v8H0z"/></svg>');
  assert.match(data, /style="fill:red"/);
});
