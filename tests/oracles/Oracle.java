// Independent re-read of HWP / HWPX files with hwplib and hwpxlib (neolord0, Apache-2.0).
// Usage: java -cp <classes> Oracle <file>...   (format is chosen by the file's magic bytes)
// Output per file: OK<TAB>path<TAB>base64(text)   or   FAIL<TAB>path<TAB>error
import java.io.FileInputStream;
import java.nio.charset.StandardCharsets;
import java.util.Base64;

public class Oracle {
    public static void main(String[] args) {
        for (String path : args) {
            try {
                byte[] magic = new byte[4];
                try (FileInputStream in = new FileInputStream(path)) { in.read(magic); }
                String text;
                if (magic[0] == 'P' && magic[1] == 'K') {
                    kr.dogfoot.hwpxlib.object.HWPXFile f =
                        kr.dogfoot.hwpxlib.reader.HWPXReader.fromFilepath(path);
                    text = kr.dogfoot.hwpxlib.tool.textextractor.TextExtractor.extract(
                        f, kr.dogfoot.hwpxlib.tool.textextractor.TextExtractMethod.InsertControlTextBetweenParagraphText,
                        false, new kr.dogfoot.hwpxlib.tool.textextractor.TextMarks());
                } else {
                    kr.dogfoot.hwplib.object.HWPFile f =
                        kr.dogfoot.hwplib.reader.HWPReader.fromFile(path);
                    text = kr.dogfoot.hwplib.tool.textextractor.TextExtractor.extract(
                        f, kr.dogfoot.hwplib.tool.textextractor.TextExtractMethod.InsertControlTextBetweenParagraphText);
                }
                System.out.println("OK\t" + path + "\t"
                    + Base64.getEncoder().encodeToString(text.getBytes(StandardCharsets.UTF_8)));
            } catch (Throwable e) {
                String msg = (e.getClass().getSimpleName() + ": " + e.getMessage()).replace('\n', ' ').replace('\t', ' ');
                System.out.println("FAIL\t" + path + "\t" + msg);
            }
        }
    }
}
