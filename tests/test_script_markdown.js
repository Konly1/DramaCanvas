"use strict";

const assert = require("assert");
const fs = require("fs");
const path = require("path");

const source = fs.readFileSync(
  path.join(__dirname, "..", "web", "app.js"),
  "utf8"
);
const start = source.indexOf("const MARKDOWN_LIMITS");
const end = source.indexOf("function resetEpisodeScriptView", start);
assert.ok(start >= 0 && end > start, "markdown renderer source not found");

function makeDocument() {
  function node(tag, nodeType) {
    return {
      nodeType,
      tag: tag || "",
      tagName: tag ? tag.toUpperCase() : "",
      className: "",
      textContent: "",
      children: [],
      append(...children) {
        this.children.push(...children);
      },
      replaceChildren() {
        this.children.length = 0;
      },
    };
  }
  return {
    createElement(tag) {
      return node(tag, 1);
    },
    createTextNode(text) {
      const created = node("", 3);
      created.textContent = String(text);
      return created;
    },
  };
}

function tagsOf(root) {
  const tags = [];
  const visit = (item) => {
    if (item.nodeType === 1) tags.push(item.tagName);
    for (const child of item.children) visit(child);
  };
  visit(root);
  return tags;
}

function textOf(root) {
  const visit = (item) => {
    if (item.nodeType === 3) return item.textContent;
    const childText = item.children.map(visit).join("");
    return childText || item.textContent;
  };
  return visit(root);
}

const document = makeDocument();
const els = {
  episodeScriptPreview: document.createElement("div"),
  episodeScriptText: { value: "" },
};

function el(tag, className, text) {
  const created = document.createElement(tag);
  if (className) created.className = className;
  if (text !== undefined && text !== null) created.textContent = String(text);
  return created;
}

function clear(container) {
  container.replaceChildren();
}

const factory = new Function(
  "document",
  "els",
  "el",
  "clear",
  source.slice(start, end) +
    "\nreturn { renderMarkdownInto, renderEpisodeScriptPreview, MARKDOWN_LIMITS };"
);
const renderer = factory(document, els, el, clear);

const sample = [
  "# 一级标题",
  "## 二级标题",
  "### 三级标题",
  "",
  "**粗体** 与 *斜体* 和 `行内代码`",
  "",
  "> 引用行",
  "",
  "- 无序一",
  "- 无序二",
  "",
  "1. 有序一",
  "2. 有序二",
  "",
  "---",
  "",
  "```js",
  "const value = 1;",
  "```",
  "",
  "<script>alert(1)</script> [链接](https://example.com) ![图](https://example.com/a.png)",
].join("\n");

const root = document.createElement("div");
renderer.renderMarkdownInto(root, sample);
const tags = tagsOf(root);
for (const tag of [
  "H1", "H2", "H3", "STRONG", "EM", "CODE", "BLOCKQUOTE", "UL", "OL",
  "LI", "HR", "PRE",
]) {
  assert.ok(tags.includes(tag), `missing ${tag}`);
}
assert.ok(!tags.includes("A"), "links must stay inactive");
assert.ok(!tags.includes("IMG"), "images must stay local/plain");
assert.ok(!tags.includes("SCRIPT"), "raw HTML must stay text");
const text = textOf(root);
assert.ok(text.includes("<script>alert(1)</script>"));
assert.ok(text.includes("[链接](https://example.com)"));
assert.ok(text.includes("![图](https://example.com/a.png)"));

els.episodeScriptText.value = "## 预览\n**同一草稿**";
renderer.renderEpisodeScriptPreview();
const previewTags = tagsOf(els.episodeScriptPreview);
assert.ok(previewTags.includes("H2"));
assert.ok(previewTags.includes("STRONG"));
assert.ok(textOf(els.episodeScriptPreview).includes("同一草稿"));

const bounded = document.createElement("div");
const huge = Array.from({ length: 5000 }, (_, index) => `# 行${index}`).join("\n");
renderer.renderMarkdownInto(bounded, huge);
const headingCount = tagsOf(bounded).filter((tag) => tag === "H1").length;
assert.ok(
  headingCount <= renderer.MARKDOWN_LIMITS.lines,
  "rendering must be line bounded"
);
assert.ok(headingCount < 5000);

console.log("script markdown runtime ok");
