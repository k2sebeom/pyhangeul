// Independent re-read of HWP / HWPX files with hwplib and hwpxlib (neolord0, Apache-2.0).
// Usage: java -cp <classes> Oracle <file>...   (format is chosen by the file's magic bytes)
// Output per file: OK<TAB>path<TAB>base64(text)<TAB>pictures   or   FAIL<TAB>path<TAB>error
// pictures: "bin:width:height:bytes" for each top-level picture, ";"-separated (bytes = size
// of the embedded data the library resolved for it, -1 when it found none).
// headers: "H|F:BOTH|EVEN|ODD:base64(text)" for each top-level header/footer, ";"-separated.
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

    public static void main(String[] args) {
        for (String path : args) {
            try {
                byte[] magic = new byte[4];
                try (FileInputStream in = new FileInputStream(path)) { in.read(magic); }
                String text;
                StringBuilder pics = new StringBuilder();
                StringBuilder hfs = new StringBuilder();
                if (magic[0] == 'P' && magic[1] == 'K') {
                    kr.dogfoot.hwpxlib.object.HWPXFile f =
                        kr.dogfoot.hwpxlib.reader.HWPXReader.fromFilepath(path);
                    text = kr.dogfoot.hwpxlib.tool.textextractor.TextExtractor.extract(
                        f, kr.dogfoot.hwpxlib.tool.textextractor.TextExtractMethod.InsertControlTextBetweenParagraphText,
                        false, new kr.dogfoot.hwpxlib.tool.textextractor.TextMarks());
                    java.util.Map<String, Integer> sizes = new java.util.HashMap<>();
                    for (kr.dogfoot.hwpxlib.object.content.context_hpf.ManifestItem it : f.contentHPFFile().manifest().items()) {
                        if (it.attachedFile() != null) sizes.put(it.id(), it.attachedFile().data().length);
                    }
                    for (kr.dogfoot.hwpxlib.object.content.section_xml.SectionXMLFile sec : f.sectionXMLFileList().items()) {
                        for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.Para para : sec.paras()) {
                            for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.Run run : para.runs()) {
                                for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.RunItem item : run.runItems()) {
                                    if (item instanceof kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.Ctrl) {
                                        for (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.CtrlItem ci :
                                                ((kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.Ctrl) item).ctrlItems()) {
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
                                    if (item instanceof kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.Picture) {
                                        kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.Picture pic =
                                            (kr.dogfoot.hwpxlib.object.content.section_xml.paragraph.object.Picture) item;
                                        String ref = pic.img().binaryItemIDRef();
                                        if (pics.length() > 0) pics.append(';');
                                        pics.append(ref).append(':').append(pic.sz().width()).append(':')
                                            .append(pic.sz().height()).append(':').append(sizes.getOrDefault(ref, -1));
                                    }
                                }
                            }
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
                    for (kr.dogfoot.hwplib.object.bodytext.Section sec : f.getBodyText().getSectionList()) {
                        for (kr.dogfoot.hwplib.object.bodytext.paragraph.Paragraph para : sec.getParagraphs()) {
                            if (para.getControlList() == null) continue;
                            for (kr.dogfoot.hwplib.object.bodytext.control.Control c : para.getControlList()) {
                                if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.ControlHeader) {
                                    kr.dogfoot.hwplib.object.bodytext.control.ControlHeader h =
                                        (kr.dogfoot.hwplib.object.bodytext.control.ControlHeader) c;
                                    addHeaderFooter(hfs, "H", hwpPage(h.getHeader().getApplyPage()), paragraphsText(h.getParagraphList()));
                                } else if (c instanceof kr.dogfoot.hwplib.object.bodytext.control.ControlFooter) {
                                    kr.dogfoot.hwplib.object.bodytext.control.ControlFooter h =
                                        (kr.dogfoot.hwplib.object.bodytext.control.ControlFooter) c;
                                    addHeaderFooter(hfs, "F", hwpPage(h.getHeader().getApplyPage()), paragraphsText(h.getParagraphList()));
                                }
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
                                    if (pics.length() > 0) pics.append(';');
                                    pics.append(id).append(':').append(pic.getHeader().getWidth()).append(':')
                                        .append(pic.getHeader().getHeight()).append(':').append(bytes);
                                }
                            }
                        }
                    }
                }
                System.out.println("OK\t" + path + "\t"
                    + Base64.getEncoder().encodeToString(text.getBytes(StandardCharsets.UTF_8))
                    + "\t" + pics + "\t" + hfs);
            } catch (Throwable e) {
                String msg = (e.getClass().getSimpleName() + ": " + e.getMessage()).replace('\n', ' ').replace('\t', ' ');
                System.out.println("FAIL\t" + path + "\t" + msg);
            }
        }
    }
}
