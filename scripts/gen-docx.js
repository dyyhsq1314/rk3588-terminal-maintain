const fs = require("fs");
const {
  Document, Packer, Paragraph, TextRun, HeadingLevel,
  AlignmentType, BorderStyle, ShadingType
} = require("docx");

const projectRoot = "C:\\Users\\29468\\Desktop\\interface transition\\codex-backup\\edge_maintain_win_prj";

const files = [
  { name: "app/main.py", desc: "后端核心（FastAPI）" },
  { name: "web/assets/maintain-app.js", desc: "前端核心（SPA 逻辑）" },
  { name: "web/index.html", desc: "HTML 页面" },
  { name: "web/config.js", desc: "前端配置" },
];

const codeRunOptions = {
  font: "Courier New",
  size: 16,  // 8pt
};

function createCodeParagraphs(code) {
  const lines = code.split(/\r?\n/);
  const paragraphs = [];
  for (const line of lines) {
    paragraphs.push(
      new Paragraph({
        spacing: { line: 240, before: 0, after: 0 },
        shading: { fill: "F5F5F5", type: ShadingType.CLEAR },
        children: [new TextRun({ ...codeRunOptions, text: line || " " })],
      })
    );
  }
  return paragraphs;
}

const children = [];

// Title
children.push(
  new Paragraph({
    heading: HeadingLevel.TITLE,
    alignment: AlignmentType.CENTER,
    spacing: { after: 200 },
    children: [new TextRun({ text: "边缘计算管理模块运维系统", bold: true, size: 44, font: "Microsoft YaHei" })],
  })
);
children.push(
  new Paragraph({
    alignment: AlignmentType.CENTER,
    spacing: { after: 400 },
    children: [new TextRun({ text: "主要源码文档", size: 28, font: "Microsoft YaHei", color: "666666" })],
  })
);

for (const file of files) {
  const filePath = `${projectRoot}\\${file.name.replace(/\//g, "\\")}`;
  const code = fs.readFileSync(filePath, "utf-8");

  children.push(
    new Paragraph({
      heading: HeadingLevel.HEADING_1,
      spacing: { before: 400, after: 100 },
      children: [new TextRun({ text: file.name, bold: true, size: 32, font: "Courier New" })],
    })
  );
  children.push(
    new Paragraph({
      spacing: { after: 200 },
      children: [
        new TextRun({ text: file.desc, size: 20, font: "Microsoft YaHei", color: "888888", italics: true }),
        new TextRun({ text: `    ${code.split(/\r?\n/).length} 行`, size: 18, font: "Courier New", color: "999999" }),
      ],
    })
  );

  children.push(...createCodeParagraphs(code));
}

const doc = new Document({
  styles: {
    default: { document: { run: { font: "Microsoft YaHei", size: 22 } } },
    paragraphStyles: [
      { id: "Heading1", name: "Heading 1", basedOn: "Normal", next: "Normal", quickFormat: true,
        run: { size: 32, bold: true, font: "Courier New" },
        paragraph: { spacing: { before: 360, after: 120 }, outlineLevel: 0 } },
    ],
  },
  sections: [{
    properties: {
      page: {
        size: { width: 12240, height: 15840 },
        margin: { top: 1080, right: 1080, bottom: 1080, left: 1080 },
      },
    },
    children,
  }],
});

Packer.toBuffer(doc).then((buffer) => {
  fs.writeFileSync("C:\\Users\\29468\\Desktop\\运维模块源码.docx", buffer);
  console.log("Done: 运维模块源码.docx");
});
