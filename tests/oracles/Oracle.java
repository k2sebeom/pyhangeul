// Independent re-read of HWP / HWPX files with hwplib and hwpxlib (neolord0, Apache-2.0).
// Usage: java -cp <classes> Oracle <file>...   (format is chosen by the file's magic bytes)
// Output per file: OK<TAB>path<TAB>base64(text)<TAB>pictures<TAB>headers<TAB>tables   or   FAIL<TAB>path<TAB>error
// pictures: "bin:width:height:bytes" for each picture (cells included, reading order),
// ";"-separated (bytes = size of the embedded data the library resolved, -1 when none).
// headers: "H|F:BOTH|EVEN|ODD:base64(text)" for each top-level header/footer, ";"-separated.
// paras: "ALIGN:left:right:indent:before:after:KIND:value" for each top-level body paragraph
// (lengths in HWPUNIT: the HWPX case branch, HWP 5 values halved), ";"-separated.
// chars: "spacing:ratio:relSz:offset:shade:MARK:hangulFace:latinFace" (Hangul slot values) of
// the first run of each top-level body paragraph, ";"-separated (shade: #RRGGBB or none).
// pages: per section "w:h:landscape:left:right:top:bottom:header:footer:gutter:startPage:
// numPos:numFormat:sideChar" (HWPX enum names, HWP 5 codes; "-:-:-1" without a page number).
// breaks: per section, one 0/1 page-break flag per body paragraph, ";"-terminated.
// heads: "KIND:id:level:b64(def):b64(marker)" for each top-level body paragraph, ";"-separated:
// KIND NONE/OUTLINE/NUMBER/BULLET, def the bullet char or "format|NUMFORMAT" of the level,
// marker what the library's own ParaHeadMaker draws (its counting is simpler than Hancom's).
// tables: "depth:rows:cols:width:cells" for each table (nested ones after their parent),
// ";"-separated; cells are "row.col.rowSpan.colSpan.width.height" plus the cell format
// (see hwpxCellFormat), ","-separated.
// places: "treatAsChar:WRAP:VERTREL:HORZREL:VALIGN:HALIGN:vertOffset:horzOffset" for each picture
// and table in the order of pictures and tables above (pictures and tables interleaved in reading
// order), ";"-separated; HWPX enum names (HWP 5 codes are written as the same names).
// shapes: "KIND:width:height:lineType:lineWidth:lineRgb:fillRgb:b64(text)" for each rectangle,
// line, ellipse and group in the top-level body paragraphs, ";"-separated (KIND RECT/LINE/
// ELLIPSE/GROUP; lineType the HWP 5 code or the HWPX name; -1 where there is none).
import java.io.FileInputStream;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

public class Oracle {
    static void addHeaderFooter(StringBuilder out, String kind, String page, String text) {
        if (out.length() > 0) out.append(';');
        out.append(kind).append(':').append(page).append(':')
            .append(Base64.getEncoder().encodeToString(text.getBytes(StandardCharsets.UTF_8)));
    }

    static String hwpPage(kr.dogfoot.hwplib.object.bodytext.control.ctrlheader.header.HeaderFooterApplyPage p) {
        if (p == null) return "BOTH";
        switch (p) {
            case EvenPage: return "EVEN";
            case OddPage: return "ODD";
            default: return "BOTH";
        }
    }

    static String paragraphsText(kr.dogfoot.hwplib.object.bodytext.paragraph.ParagraphList list) throws Exception {
        StringBuilder sb = new StringBuilder();
        for (kr.dogfoot.hwplib.object.bodytext.paragraph.Paragraph p : list.getParagraphs()) {
            if (sb.length() > 0) sb.append('\n');
            sb.append(p.getNormalString());
        }
        return sb.toString();
    }

    static void addTable(StringBuilder out, int depth, int rows, int cols, long width, StringBuilder cells) {
        if (out.length() > 0) out.append(';');
        out.append(depth).append(':').append(rows).append(':').append(cols).append(':')
            .append(width).append(':').append(cells);
    }

    static final StringBuilder PLACES = new StringBuilder();
    static final String[] WRAPS = {"SQUARE", "TOP_AND_BOTTOM", "BEHIND_TEXT", "IN_FRONT_OF_TEXT"};
    static final String[] VRELS = {"PAPER", "PAGE", "PARA"};
    static final String[] HRELS = {"PAPER", "PAGE", "COLUMN", "PARA"};
    static final String[] VALIGNS = {"TOP", "CENTER", "BOTTOM", "INSIDE", "OUTSIDE"};
    static final String[] HALIGNS = {"LEFT", "CENTER", "RIGHT", "INSIDE", "OUTSIDE"};

    static void addPlace(boolean inline, String wrap, String vrel, String hrel, String valign, String halign, long vo, long ho) {
        if (PLACES.length() > 0) PLACES.append(';');
        PLACES.append(inline ? 1 : 0).append(':').append(wrap).append(':').append(vrel).append(':').append(hrel).append(':')
            .append(valign).append(':').append(halign).append(':').append(vo).append(':').append(ho);
    }

    static void hwpxPlace(kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.shapeobject.ShapeObject<?> o) {
        kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.shapeobject.ShapePosition p = o.pos();
        addPlace(Boolean.TRUE.equals(p.treatAsChar()), o.textWrap().str(), p.vertRelTo().str(), p.horzRelTo().str(),
            p.vertAlign().str(), p.horzAlign().str(), p.vertOffset(), p.horzOffset());
    }

    static void hwpPlace(kr.dogfoot.hwplib.object.bodytext.control.ctrlheader.CtrlHeaderGso h) {
        kr.dogfoot.hwplib.object.bodytext.control.ctrlheader.gso.GsoHeaderProperty p = h.getProperty();
        addPlace(p.isLikeWord(), WRAPS[p.getTextFlowMethod().getValue()], VRELS[p.getVertRelTo().getValue()],
            HRELS[p.getHorzRelTo().getValue()], VALIGNS[p.getVertRelativeArrange().getValue()],
            HALIGNS[p.getHorzRelativeArrange().getValue()], h.getyOffset(), h.getxOffset());
    }

    static final StringBuilder SHAPES = new StringBuilder();

    static void addShape(String kind, long w, long h, String type, long lw, long lc, long fill, String text) {
        if (SHAPES.length() > 0) SHAPES.append(';');
        SHAPES.append(kind).append(':').append(w).append(':').append(h).append(':').append(type).append(':')
            .append(lw).append(':').append(lc).append(':').append(fill).append(':')
            .append(Base64.getEncoder().encodeToString(text.getBytes(StandardCharsets.UTF_8)));
    }

    static void hwpShape(kr.dogfoot.hwplib.object.bodytext.control.Control c) throws Exception {
        String kind;
        if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.gso.ControlRectangle) kind = "RECT";
        else if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.gso.ControlLine) kind = "LINE";
        else if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.gso.ControlEllipse) kind = "ELLIPSE";
        else if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.gso.ControlContainer) kind = "GROUP";
        else return;
        kr.dogfoot.hwplib.object.bodytext.control.gso.GsoControl g = (kr.dogfoot.hwplib.object.bodytext.control.gso.GsoControl) c;
        String type = "-1";
        long lw = -1, lc = -1, fill = -1;
        String text = "";
        if (g.getShapeComponent() instanceof kr.dogfoot.hwplib.object.bodytext.control.gso.shapecomponent.ShapeComponentNormal) {
            kr.dogfoot.hwplib.object.bodytext.control.gso.shapecomponent.ShapeComponentNormal n =
                (kr.dogfoot.hwplib.object.bodytext.control.gso.shapecomponent.ShapeComponentNormal) g.getShapeComponent();
            if (n.getLineInfo() != null) {
                type = String.valueOf(n.getLineInfo().getProperty().getLineType().getValue());
                lw = n.getLineInfo().getThickness();
                lc = refRgb(n.getLineInfo().getColor().getValue());
            }
            if (n.getFillInfo() != null && n.getFillInfo().getType().hasPatternFill()) {
                fill = refRgb(n.getFillInfo().getPatternFill().getBackColor().getValue());
            }
        }
        if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.gso.ControlRectangle) {
            kr.dogfoot.hwplib.object.bodytext.control.gso.ControlRectangle r = (kr.dogfoot.hwplib.object.bodytext.control.gso.ControlRectangle) c;
            if (r.getTextBox() != null) text = paragraphsText(r.getTextBox().getParagraphList());
        }
        if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.gso.ControlEllipse) {
            kr.dogfoot.hwplib.object.bodytext.control.gso.ControlEllipse e = (kr.dogfoot.hwplib.object.bodytext.control.gso.ControlEllipse) c;
            if (e.getTextBox() != null) text = paragraphsText(e.getTextBox().getParagraphList());
        }
        addShape(kind, g.getHeader().getWidth(), g.getHeader().getHeight(), type, lw, lc, fill, text);
    }

    static void hwpxShape(kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.RunItem item) throws Exception {
        String kind;
        if (item instanceof kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.Rectangle) kind = "RECT";
        else if (item instanceof kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.Line) kind = "LINE";
        else if (item instanceof kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.Ellipse) kind = "ELLIPSE";
        else if (item instanceof kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.Container) kind = "GROUP";
        else return;
        kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.shapeobject.ShapeObject<?> o =
            (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.shapeobject.ShapeObject<?>) item;
        String type = "-1";
        long lw = -1, lc = -1, fill = -1;
        String text = "";
        if (item instanceof kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.drawingobject.DrawingObject) {
            kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.drawingobject.DrawingObject<?> d =
                (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.drawingobject.DrawingObject<?>) item;
            if (d.lineShape() != null) {
                type = d.lineShape().style() == null ? "-1" : d.lineShape().style().str();
                lw = d.lineShape().width() == null ? -1 : d.lineShape().width();
                lc = hexRgb(d.lineShape().color());
            }
            if (d.fillBrush() != null && d.fillBrush().winBrush() != null) fill = hexRgb(d.fillBrush().winBrush().faceColor());
            if (d.drawText() != null && d.drawText().subList() != null) {
                text = kr.dogfoot.hwpxlib.tool.textextractor.TextExtractor.extractFrom(
                    d.drawText().subList(), kr.dogfoot.hwpxlib.tool.textextractor.TextExtractMethod.InsertControlTextBetweenParagraphText,
                    new kr.dogfoot.hwpxlib.tool.textextractor.TextMarks(), null, null);
            }
        }
        addShape(kind, o.sz().width(), o.sz().height(), type, lw, lc, fill, text);
    }

    static void addPicture(StringBuilder pics, String ref, long w, long h, int bytes) {
        if (pics.length() > 0) pics.append(';');
        pics.append(ref).append(':').append(w).append(':').append(h).append(':').append(bytes);
    }

    // Cell format, appended to the cell's numbers: vertAlign, margins (-1 when the cell uses the
    // table's), header flag, then type.width.rgb for left/right/top/bottom and the fill rgb (-1: none).
    static long hexRgb(String c) {
        if (c == null || !c.startsWith("#")) return -1;
        return Long.parseLong(c.substring(1), 16);
    }

    static long refRgb(long ref) {
        return ((ref & 0xFF) << 16) | (ref & 0xFF00) | ((ref >> 16) & 0xFF);
    }

    static void hwpxBorder(StringBuilder out, kr.dogfoot.hwpxlib.object.content.header_xml.references.borderfill.Border b) {
        out.append('.').append(b == null || b.type() == null ? -1 : b.type().index())
            .append('.').append(b == null || b.width() == null ? -1 : b.width().index())
            .append('.').append(b == null ? -1 : hexRgb(b.color()));
    }

    static void hwpxCellFormat(StringBuilder out, kr.dogfoot.hwpxlib.object.HWPXFile f,
                               kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.table.Tc tc) {
        kr.dogfoot.hwpxlib.object.content.section_xml.SubList sl = tc.subList();
        out.append('.').append(sl == null || sl.vertAlign() == null ? 1 : sl.vertAlign().ordinal());
        boolean own = Boolean.TRUE.equals(tc.hasMargin()) && tc.cellMargin() != null;
        out.append('.').append(own ? tc.cellMargin().left() : -1).append('.').append(own ? tc.cellMargin().right() : -1)
            .append('.').append(own ? tc.cellMargin().top() : -1).append('.').append(own ? tc.cellMargin().bottom() : -1);
        out.append('.').append(Boolean.TRUE.equals(tc.header()) ? 1 : 0);
        kr.dogfoot.hwpxlib.object.content.header_xml.references.BorderFill bf = null;
        for (kr.dogfoot.hwpxlib.object.content.header_xml.references.BorderFill x :
                f.headerXMLFile().refList().borderFills().items()) {
            if (x.id().equals(tc.borderFillIDRef())) bf = x;
        }
        hwpxBorder(out, bf == null ? null : bf.leftBorder());
        hwpxBorder(out, bf == null ? null : bf.rightBorder());
        hwpxBorder(out, bf == null ? null : bf.topBorder());
        hwpxBorder(out, bf == null ? null : bf.bottomBorder());
        long fill = -1;
        if (bf != null && bf.fillBrush() != null && bf.fillBrush().winBrush() != null) {
            fill = hexRgb(bf.fillBrush().winBrush().faceColor());
        }
        out.append('.').append(fill);
    }

    static void hwpBorder(StringBuilder out, kr.dogfoot.hwplib.object.docinfo.borderfill.EachBorder b) {
        out.append('.').append(b.getType().getValue()).append('.').append(b.getThickness().getValue())
            .append('.').append(refRgb(b.getColor().getValue()));
    }

    static void hwpCellFormat(StringBuilder out, kr.dogfoot.hwplib.object.HWPFile f,
                              kr.dogfoot.hwplib.object.bodytext.control.table.ListHeaderForCell lh) {
        out.append('.').append(lh.getProperty().getTextVerticalAlignment().getValue());
        boolean own = lh.getProperty().isApplyInnerMagin();
        out.append('.').append(own ? lh.getLeftMargin() : -1).append('.').append(own ? lh.getRightMargin() : -1)
            .append('.').append(own ? lh.getTopMargin() : -1).append('.').append(own ? lh.getBottomMargin() : -1);
        out.append('.').append((lh.getProperty().getValue() >> 18) & 1);
        java.util.ArrayList<kr.dogfoot.hwplib.object.docinfo.BorderFill> list = f.getDocInfo().getBorderFillList();
        int id = lh.getBorderFillId();
        if (id < 1 || id > list.size()) {
            for (int i = 0; i < 13; i++) out.append(".-1");
            return;
        }
        kr.dogfoot.hwplib.object.docinfo.BorderFill bf = list.get(id - 1);
        hwpBorder(out, bf.getLeftBorder());
        hwpBorder(out, bf.getRightBorder());
        hwpBorder(out, bf.getTopBorder());
        hwpBorder(out, bf.getBottomBorder());
        long fill = -1;
        if (bf.getFillInfo().getType().hasPatternFill()) fill = refRgb(bf.getFillInfo().getPatternFill().getBackColor().getValue());
        out.append('.').append(fill);
    }

    // Pictures and tables in reading order, descending into table cells.
    static void hwpxObjects(kr.dogfoot.hwpxlib.object.HWPXFile f, Iterable<kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.Para> paras, int depth,
                            java.util.Map<String, Integer> sizes, StringBuilder pics, StringBuilder tables) {
        for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.Para para : paras) {
            for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.Run run : para.runs()) {
                for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.RunItem item : run.runItems()) {
                    if (item instanceof kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.Picture) {
                        kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.Picture pic =
                            (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.Picture) item;
                        String ref = pic.img().binaryItemIDRef();
                        addPicture(pics, ref, pic.sz().width(), pic.sz().height(), sizes.getOrDefault(ref, -1));
                        hwpxPlace(pic);
                    } else if (item instanceof kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.Table) {
                        kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.Table t =
                            (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.Table) item;
                        StringBuilder cells = new StringBuilder();
                        for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.table.Tr tr : t.trs()) {
                            for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.table.Tc tc : tr.tcs()) {
                                if (cells.length() > 0) cells.append(',');
                                cells.append(tc.cellAddr().rowAddr()).append('.').append(tc.cellAddr().colAddr()).append('.')
                                    .append(tc.cellSpan().rowSpan()).append('.').append(tc.cellSpan().colSpan()).append('.')
                                    .append(tc.cellSz().width()).append('.').append(tc.cellSz().height());
                                hwpxCellFormat(cells, f, tc);
                            }
                        }
                        addTable(tables, depth, t.rowCnt(), t.colCnt(), t.sz().width(), cells);
                        hwpxPlace(t);
                        for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.table.Tr tr : t.trs()) {
                            for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.table.Tc tc : tr.tcs()) {
                                if (tc.subList() != null) hwpxObjects(f, tc.subList().paras(), depth + 1, sizes, pics, tables);
                            }
                        }
                    }
                }
            }
        }
    }

    static void hwpObjects(kr.dogfoot.hwplib.object.HWPFile f, Iterable<kr.dogfoot.hwplib.object.bodytext.paragraph.Paragraph> paras,
                           int depth, java.util.Map<String, Integer> sizes, StringBuilder pics, StringBuilder tables) {
        for (kr.dogfoot.hwplib.object.bodytext.paragraph.Paragraph para : paras) {
            if (para.getControlList() == null) continue;
            for (kr.dogfoot.hwplib.object.bodytext.control.Control c : para.getControlList()) {
                if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.gso.ControlPicture) {
                    kr.dogfoot.hwplib.object.bodytext.control.gso.ControlPicture pic =
                        (kr.dogfoot.hwplib.object.bodytext.control.gso.ControlPicture) c;
                    // The picture's bin id is a 1-based position in DocInfo's BIN_DATA
                    // list; that record holds the storage id used in the stream name.
                    int id = pic.getShapeComponentPicture().getPictureInfo().getBinItemID();
                    int bytes = -1;
                    java.util.ArrayList<kr.dogfoot.hwplib.object.docinfo.BinData> list = f.getDocInfo().getBinDataList();
                    if (id >= 1 && id <= list.size()) {
                        kr.dogfoot.hwplib.object.docinfo.BinData bd = list.get(id - 1);
                        String name = String.format("BIN%04X.%s", bd.getBinDataID(), bd.getExtensionForEmbedding());
                        for (java.util.Map.Entry<String, Integer> e : sizes.entrySet()) {
                            if (e.getKey().equalsIgnoreCase(name)) bytes = e.getValue();
                        }
                    }
                    addPicture(pics, String.valueOf(id), pic.getHeader().getWidth(), pic.getHeader().getHeight(), bytes);
                    hwpPlace(pic.getHeader());
                } else if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.ControlTable) {
                    kr.dogfoot.hwplib.object.bodytext.control.ControlTable t =
                        (kr.dogfoot.hwplib.object.bodytext.control.ControlTable) c;
                    StringBuilder cells = new StringBuilder();
                    for (kr.dogfoot.hwplib.object.bodytext.control.table.Row row : t.getRowList()) {
                        for (kr.dogfoot.hwplib.object.bodytext.control.table.Cell cell : row.getCellList()) {
                            kr.dogfoot.hwplib.object.bodytext.control.table.ListHeaderForCell lh = cell.getListHeader();
                            if (cells.length() > 0) cells.append(',');
                            cells.append(lh.getRowIndex()).append('.').append(lh.getColIndex()).append('.')
                                .append(lh.getRowSpan()).append('.').append(lh.getColSpan()).append('.')
                                .append(lh.getWidth()).append('.').append(lh.getHeight());
                            hwpCellFormat(cells, f, lh);
                        }
                    }
                    addTable(tables, depth, t.getTable().getRowCount(), t.getTable().getColumnCount(), t.getHeader().getWidth(), cells);
                    hwpPlace(t.getHeader());
                    for (kr.dogfoot.hwplib.object.bodytext.control.table.Row row : t.getRowList()) {
                        for (kr.dogfoot.hwplib.object.bodytext.control.table.Cell cell : row.getCellList()) {
                            hwpObjects(f, java.util.Arrays.asList(cell.getParagraphList().getParagraphs()), depth + 1, sizes, pics, tables);
                        }
                    }
                }
            }
        }
    }

    static void addPara(StringBuilder out, String align, long left, long right, long indent,
                        long before, long after, String kind, long value) {
        if (out.length() > 0) out.append(';');
        out.append(align).append(':').append(left).append(':').append(right).append(':').append(indent)
            .append(':').append(before).append(':').append(after).append(':').append(kind).append(':').append(value);
    }

    static long v(kr.dogfoot.hwpxlib.object.common.baseobject.ValueAndUnit x) {
        return x == null || x.value() == null ? 0 : x.value();
    }

    static void hwpxPara(kr.dogfoot.hwpxlib.object.HWPXFile f, String id, StringBuilder out) {
        for (kr.dogfoot.hwpxlib.object.content.header_xml.references.ParaPr pp :
                f.headerXMLFile().refList().paraProperties().items()) {
            if (!pp.id().equals(id)) continue;
            kr.dogfoot.hwpxlib.object.content.header_xml.references.parapr.ParaMargin m = pp.margin();
            kr.dogfoot.hwpxlib.object.content.header_xml.references.parapr.LineSpacing ls = pp.lineSpacing();
            for (kr.dogfoot.hwpxlib.object.common.compatibility.Switch sw : pp.switchList()) {
                for (kr.dogfoot.hwpxlib.object.common.compatibility.Case c : sw.caseObjects()) {
                    for (kr.dogfoot.hwpxlib.object.common.HWPXObject o : c.children()) {
                        if (o instanceof kr.dogfoot.hwpxlib.object.content.header_xml.references.parapr.ParaMargin)
                            m = (kr.dogfoot.hwpxlib.object.content.header_xml.references.parapr.ParaMargin) o;
                        if (o instanceof kr.dogfoot.hwpxlib.object.content.header_xml.references.parapr.LineSpacing)
                            ls = (kr.dogfoot.hwpxlib.object.content.header_xml.references.parapr.LineSpacing) o;
                    }
                }
            }
            addPara(out, pp.align().horizontal().str(), v(m.left()), v(m.right()), v(m.intent()),
                v(m.prev()), v(m.next()), ls.type().str(), ls.value());
            return;
        }
        addPara(out, "?", 0, 0, 0, 0, 0, "?", 0);
    }

    static String b64(String s) {
        return Base64.getEncoder().encodeToString((s == null ? "" : s).getBytes(StandardCharsets.UTF_8));
    }

    static void addHead(StringBuilder out, String kind, String id, int level, String def, String marker) {
        if (out.length() > 0) out.append(';');
        out.append(kind).append(':').append(id).append(':').append(level).append(':')
            .append(b64(def)).append(':').append(b64(marker));
    }

    static void hwpxHead(kr.dogfoot.hwpxlib.object.HWPXFile f, kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.Para para,
                         kr.dogfoot.hwpxlib.tool.textextractor.paraHead.ParaHeadMaker maker, StringBuilder out) {
        kr.dogfoot.hwpxlib.object.content.header_xml.RefList refs = f.headerXMLFile().refList();
        String marker = maker.make(para);
        for (kr.dogfoot.hwpxlib.object.content.header_xml.references.ParaPr pp : refs.paraProperties().items()) {
            if (!pp.id().equals(para.paraPrIDRef())) continue;
            kr.dogfoot.hwpxlib.object.content.header_xml.references.parapr.Heading h = pp.heading();
            String kind = h == null || h.type() == null ? "NONE" : h.type().str();
            String id = h == null ? "0" : h.idRef();
            int level = h == null || h.level() == null ? 0 : h.level();
            String def = "";
            if ("BULLET".equals(kind) && refs.bullets() != null) {
                for (kr.dogfoot.hwpxlib.object.content.header_xml.references.Bullet b : refs.bullets().items())
                    if (b.id().equals(id)) def = b._char();
            } else if ("NUMBER".equals(kind) && refs.numberings() != null) {
                for (kr.dogfoot.hwpxlib.object.content.header_xml.references.Numbering n : refs.numberings().items()) {
                    if (!n.id().equals(id)) continue;
                    for (kr.dogfoot.hwpxlib.object.content.header_xml.references.numbering.ParaHead ph : n.paraHeads())
                        if (ph.level() != null && ph.level() == level + 1)
                            def = (ph.text() == null ? "" : ph.text()) + "|" + ph.numFormat().str();
                }
            }
            addHead(out, kind, id, level, def, marker);
            return;
        }
        addHead(out, "NONE", "0", 0, "", marker);
    }

    static void hwpHead(kr.dogfoot.hwplib.object.HWPFile f, kr.dogfoot.hwplib.object.bodytext.paragraph.Paragraph para,
                        kr.dogfoot.hwplib.tool.textextractor.paraHead.ParaHeadMaker maker, StringBuilder out) throws Exception {
        String[] kinds = {"NONE", "OUTLINE", "NUMBER", "BULLET"};
        String[] formats = {"DIGIT", "CIRCLED_DIGIT", "ROMAN_CAPITAL", "ROMAN_SMALL", "LATIN_CAPITAL", "LATIN_SMALL",
            "CIRCLED_LATIN_CAPITAL", "CIRCLED_LATIN_SMALL", "HANGUL_SYLLABLE", "CIRCLED_HANGUL_SYLLABLE",
            "HANGUL_JAMO", "CIRCLED_HANGUL_JAMO", "HANGUL_PHONETIC", "IDEOGRAPH", "CIRCLED_IDEOGRAPH"};
        kr.dogfoot.hwplib.object.docinfo.ParaShape ps =
            f.getDocInfo().getParaShapeList().get(para.getHeader().getParaShapeId());
        int k = ps.getProperty1().getParaHeadShape().getValue();
        int id = ps.getParaHeadId();
        int level = ps.getProperty1().getParaLevel();
        String def = "";
        if (k == 3 && id >= 1 && id <= f.getDocInfo().getBulletList().size()) {
            def = f.getDocInfo().getBulletList().get(id - 1).getBulletChar().toUTF16LEString();
        } else if (k == 2 && id >= 1 && id <= f.getDocInfo().getNumberingList().size()) {
            kr.dogfoot.hwplib.object.docinfo.numbering.LevelNumbering lv =
                f.getDocInfo().getNumberingList().get(id - 1).getLevelNumbering(level + 1);
            def = lv.getNumberFormat().toUTF16LEString() + "|"
                + formats[lv.getParagraphHeadInfo().getProperty().getParagraphNumberFormat().getValue()];
        }
        addHead(out, kinds[k], String.valueOf(id), level, def, maker.paraHeadString(para));
    }

    static void hwpPara(kr.dogfoot.hwplib.object.HWPFile f, int id, StringBuilder out) {
        kr.dogfoot.hwplib.object.docinfo.ParaShape ps = f.getDocInfo().getParaShapeList().get(id);
        String[] aligns = {"JUSTIFY", "LEFT", "RIGHT", "CENTER", "DISTRIBUTE", "DISTRIBUTE_SPACE"};
        String[] kinds = {"PERCENT", "FIXED", "BETWEEN_LINES", "AT_LEAST"};
        int kind = ps.getProperty3().getLineSpaceSort().getValue();
        long value = ps.getLineSpace2();
        if (kind != 0) value /= 2;
        addPara(out, aligns[ps.getProperty1().getAlignment().getValue()], ps.getLeftMargin() / 2,
            ps.getRightMargin() / 2, ps.getIndent() / 2, ps.getTopParaSpace() / 2,
            ps.getBottomParaSpace() / 2, kinds[kind], value);
    }

    static final String[] MARKS = {"NONE", "DOT_ABOVE", "RING_ABOVE", "TILDE", "CARON", "SIDE", "COLON",
        "GRAVE_ACCENT", "ACUTE_ACCENT", "CIRCUMFLEX", "MACRON", "HOOK_ABOVE", "DOT_BELOW"};

    static void addChar(StringBuilder out, long spacing, long ratio, long relSz, long offset, String shade,
                        String mark, String hangul, String latin) {
        if (out.length() > 0) out.append(';');
        out.append(spacing).append(':').append(ratio).append(':').append(relSz).append(':').append(offset)
            .append(':').append(shade).append(':').append(mark).append(':').append(hangul).append(':').append(latin);
    }

    static String hwpxFace(kr.dogfoot.hwpxlib.object.HWPXFile f, String lang, String id) {
        kr.dogfoot.hwpxlib.object.content.header_xml.references.Fontfaces ffs = f.headerXMLFile().refList().fontfaces();
        for (int i = 0; i < ffs.countOfFontface(); i++) {
            kr.dogfoot.hwpxlib.object.content.header_xml.references.Fontface ff = ffs.getFontface(i);
            if (!ff.lang().toString().equalsIgnoreCase(lang)) continue;
            for (kr.dogfoot.hwpxlib.object.content.header_xml.references.fontface.Font font : ff.fonts()) {
                if (font.id().equals(id)) return font.face();
            }
        }
        return "?";
    }

    static void hwpxChar(kr.dogfoot.hwpxlib.object.HWPXFile f, kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.Para para, StringBuilder out) {
        String id = para.countOfRun() > 0 ? para.getRun(0).charPrIDRef() : "0";
        for (kr.dogfoot.hwpxlib.object.content.header_xml.references.CharPr cp :
                f.headerXMLFile().refList().charProperties().items()) {
            if (!cp.id().equals(id)) continue;
            String shade = cp.shadeColor() == null ? "none" : cp.shadeColor();
            addChar(out, cp.spacing().hangul(), cp.ratio().hangul(), cp.relSz().hangul(), cp.offset().hangul(),
                shade.startsWith("#") ? shade.toUpperCase() : "none", cp.symMark() == null ? "NONE" : cp.symMark().str(),
                hwpxFace(f, "HANGUL", cp.fontRef().hangul()), hwpxFace(f, "LATIN", cp.fontRef().latin()));
            return;
        }
        addChar(out, 0, 0, 0, 0, "?", "?", "?", "?");
    }

    static void hwpChar(kr.dogfoot.hwplib.object.HWPFile f, kr.dogfoot.hwplib.object.bodytext.paragraph.Paragraph para, StringBuilder out) {
        int id = (int) para.getCharShape().getPositonShapeIdPairList().get(0).getShapeId();
        kr.dogfoot.hwplib.object.docinfo.CharShape cs = f.getDocInfo().getCharShapeList().get(id);
        long shade = cs.getShadeColor().getValue();
        String shadeStr = (shade >>> 24) != 0 ? "none" : String.format("#%02X%02X%02X", shade & 0xFF, (shade >> 8) & 0xFF, (shade >> 16) & 0xFF);
        addChar(out, cs.getCharSpaces().getHangul(), cs.getRatios().getHangul(), cs.getRelativeSizes().getHangul(),
            cs.getCharOffsets().getHangul(), shadeStr, MARKS[cs.getProperty().getEmphasisSort().getValue()],
            f.getDocInfo().getHangulFaceNameList().get(cs.getFaceNameIds().getHangul()).getName(),
            f.getDocInfo().getEnglishFaceNameList().get(cs.getFaceNameIds().getLatin()).getName());
    }

    public static void main(String[] args) {
        for (String path : args) {
            try {
                byte[] magic = new byte[4];
                try (FileInputStream in = new FileInputStream(path)) { in.read(magic); }
                String text;
                StringBuilder pics = new StringBuilder();
                StringBuilder hfs = new StringBuilder();
                StringBuilder tables = new StringBuilder();
                StringBuilder paras = new StringBuilder();
                StringBuilder chars = new StringBuilder();
                StringBuilder pages = new StringBuilder();
                StringBuilder breaks = new StringBuilder();
                StringBuilder heads = new StringBuilder();
                PLACES.setLength(0);
                SHAPES.setLength(0);
                if (magic[0] == 'P' && magic[1] == 'K') {
                    kr.dogfoot.hwpxlib.object.HWPXFile f =
                        kr.dogfoot.hwpxlib.reader.HWPXReader.fromFilepath(path);
                    text = kr.dogfoot.hwpxlib.tool.textextractor.TextExtractor.extract(
                        f, kr.dogfoot.hwpxlib.tool.textextractor.TextExtractMethod.InsertControlTextBetweenParagraphText,
                        false, new kr.dogfoot.hwpxlib.tool.textextractor.TextMarks());
                    java.util.Map<String, Integer> sizes = new java.util.HashMap<>();
                    for (kr.dogfoot.hwpxlib.object.content.context_hpf.ManifestItem it : f.contentHPFFile().manifest().items()) {
                        if (it.attachedFile() != null && it.attachedFile().data() != null) sizes.put(it.id(), it.attachedFile().data().length);
                    }
                    kr.dogfoot.hwpxlib.tool.textextractor.paraHead.ParaHeadMaker xmaker =
                        new kr.dogfoot.hwpxlib.tool.textextractor.paraHead.ParaHeadMaker(f);
                    for (kr.dogfoot.hwpxlib.object.content.section_xml.SectionXMLFile sec : f.sectionXMLFileList().items()) {
                        xmaker.startSection();
                        kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.secpr.SecPr secPr = null;
                        kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.ctrl.PageNum pageNum = null;
                        for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.Para para : sec.paras()) {
                            hwpxPara(f, para.paraPrIDRef(), paras);
                            hwpxHead(f, para, xmaker, heads);
                            hwpxChar(f, para, chars);
                            breaks.append(Boolean.TRUE.equals(para.pageBreak()) ? '1' : '0');
                            for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.Run run : para.runs()) {
                                if (run.secPr() != null && secPr == null) secPr = run.secPr();
                                for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.RunItem item : run.runItems()) {
                                    hwpxShape(item);
                                    if (item instanceof kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.Ctrl) {
                                        for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.CtrlItem ci :
                                                ((kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.Ctrl) item).ctrlItems()) {
                                            if (ci instanceof kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.ctrl.PageNum && pageNum == null) {
                                                pageNum = (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.ctrl.PageNum) ci;
                                            }
                                            if (ci instanceof kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.ctrl.inner.HeaderFooterCore) {
                                                kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.ctrl.inner.HeaderFooterCore<?> hf =
                                                    (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.ctrl.inner.HeaderFooterCore<?>) ci;
                                                String t = hf.subList() == null ? "" : kr.dogfoot.hwpxlib.tool.textextractor.TextExtractor.extractFrom(
                                                    hf.subList(), kr.dogfoot.hwpxlib.tool.textextractor.TextExtractMethod.InsertControlTextBetweenParagraphText,
                                                    new kr.dogfoot.hwpxlib.tool.textextractor.TextMarks(), null, null);
                                                String kind = ci instanceof kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.ctrl.Footer ? "F" : "H";
                                                String page = hf.applyPageType() == null ? "BOTH" : hf.applyPageType().str();
                                                addHeaderFooter(hfs, kind, page, t);
                                            }
                                        }
                                    }
                                }
                            }
                        }
                        hwpxObjects(f, sec.paras(), 0, sizes, pics, tables);
                        breaks.append(';');
                        if (secPr != null && secPr.pagePr() != null) {
                            kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.secpr.pagepr.PagePr pp = secPr.pagePr();
                            kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.secpr.pagepr.PageMargin m = pp.margin();
                            String pn = pageNum == null ? "-:-:-1" : pageNum.pos().str() + ":" + pageNum.formatType().str() + ":"
                                + (pageNum.sideChar() == null || pageNum.sideChar().isEmpty() ? -1 : (int) pageNum.sideChar().charAt(0));
                            pages.append(pp.width()).append(':').append(pp.height()).append(':')
                                .append(pp.landscape() == kr.dogfoot.hwpxlib.object.content.section_xml.enumtype.PageDirection.NARROWLY ? 1 : 0).append(':')
                                .append(m.left()).append(':').append(m.right()).append(':').append(m.top()).append(':').append(m.bottom()).append(':')
                                .append(m.header()).append(':').append(m.footer()).append(':').append(m.gutter()).append(':')
                                .append(secPr.startNum() == null || secPr.startNum().page() == null ? 0 : secPr.startNum().page()).append(':')
                                .append(pn).append(';');
                        }
                    }
                } else {
                    kr.dogfoot.hwplib.object.HWPFile f =
                        kr.dogfoot.hwplib.reader.HWPReader.fromFile(path);
                    text = kr.dogfoot.hwplib.tool.textextractor.TextExtractor.extract(
                        f, kr.dogfoot.hwplib.tool.textextractor.TextExtractMethod.InsertControlTextBetweenParagraphText);
                    java.util.Map<String, Integer> sizes = new java.util.HashMap<>();
                    for (kr.dogfoot.hwplib.object.bindata.EmbeddedBinaryData b : f.getBinData().getEmbeddedBinaryDataList()) {
                        sizes.put(b.getName(), b.getData() == null ? -1 : b.getData().length);
                    }
                    kr.dogfoot.hwplib.tool.textextractor.paraHead.ParaHeadMaker maker =
                        new kr.dogfoot.hwplib.tool.textextractor.paraHead.ParaHeadMaker(f);
                    for (kr.dogfoot.hwplib.object.bodytext.Section sec : f.getBodyText().getSectionList()) {
                        maker.startSection(sec);
                        kr.dogfoot.hwplib.object.bodytext.control.ControlSectionDefine secd = null;
                        kr.dogfoot.hwplib.object.bodytext.control.ControlPageNumberPosition pgnp = null;
                        for (kr.dogfoot.hwplib.object.bodytext.paragraph.Paragraph para : sec.getParagraphs()) {
                            hwpPara(f, para.getHeader().getParaShapeId(), paras);
                            hwpHead(f, para, maker, heads);
                            hwpChar(f, para, chars);
                            breaks.append(para.getHeader().getDivideSort().isDividePage() ? '1' : '0');
                            if (para.getControlList() == null) continue;
                            for (kr.dogfoot.hwplib.object.bodytext.control.Control c : para.getControlList()) {
                                hwpShape(c);
                                if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.ControlSectionDefine && secd == null) {
                                    secd = (kr.dogfoot.hwplib.object.bodytext.control.ControlSectionDefine) c;
                                } else if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.ControlPageNumberPosition && pgnp == null) {
                                    pgnp = (kr.dogfoot.hwplib.object.bodytext.control.ControlPageNumberPosition) c;
                                } else if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.ControlHeader) {
                                    kr.dogfoot.hwplib.object.bodytext.control.ControlHeader h =
                                        (kr.dogfoot.hwplib.object.bodytext.control.ControlHeader) c;
                                    addHeaderFooter(hfs, "H", hwpPage(h.getHeader().getApplyPage()), paragraphsText(h.getParagraphList()));
                                } else if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.ControlFooter) {
                                    kr.dogfoot.hwplib.object.bodytext.control.ControlFooter h =
                                        (kr.dogfoot.hwplib.object.bodytext.control.ControlFooter) c;
                                    addHeaderFooter(hfs, "F", hwpPage(h.getHeader().getApplyPage()), paragraphsText(h.getParagraphList()));
                                }
                            }
                        }
                        hwpObjects(f, java.util.Arrays.asList(sec.getParagraphs()), 0, sizes, pics, tables);
                        breaks.append(';');
                        if (secd != null) {
                            kr.dogfoot.hwplib.object.bodytext.control.sectiondefine.PageDef pd = secd.getPageDef();
                            String pn = "-:-:-1";
                            if (pgnp != null) {
                                String side = pgnp.getHeader().getAfterDecorationLetter().toUTF16LEString();
                                pn = pgnp.getHeader().getProperty().getNumberPosition().getValue() + ":"
                                    + pgnp.getHeader().getProperty().getNumberShape().getValue() + ":"
                                    + (side == null || side.isEmpty() ? -1 : (int) side.charAt(0));
                            }
                            pages.append(pd.getPaperWidth()).append(':').append(pd.getPaperHeight()).append(':')
                                .append(pd.getProperty().getPaperDirection().getValue()).append(':')
                                .append(pd.getLeftMargin()).append(':').append(pd.getRightMargin()).append(':')
                                .append(pd.getTopMargin()).append(':').append(pd.getBottomMargin()).append(':')
                                .append((int) pd.getHeaderMargin()).append(':').append((int) pd.getFooterMargin()).append(':')
                                .append(pd.getGutterMargin()).append(':')
                                .append(secd.getHeader().getPageStartNumber()).append(':').append(pn).append(';');
                        }
                    }
                }
                System.out.println("OK\t" + path + "\t"
                    + Base64.getEncoder().encodeToString(text.getBytes(StandardCharsets.UTF_8))
                    + "\t" + pics + "\t" + hfs + "\t" + tables + "\t" + paras + "\t" + chars
                    + "\t" + pages + "\t" + breaks + "\t" + heads + "\t" + PLACES + "\t" + SHAPES);
            } catch (Throwable e) {
                String msg = (e.getClass().getSimpleName() + ": " + e.getMessage()).replace('\n', ' ').replace('\t', ' ');
                System.out.println("FAIL\t" + path + "\t" + msg);
            }
        }
    }
}
