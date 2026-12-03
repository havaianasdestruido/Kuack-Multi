/*
 * Wrapper de diagnóstico/controle para o CompileLatestClientHeadless do Kuack-1.8.
 *
 * Dois problemas que ele resolve:
 *
 * 1) DIAGNÓSTICO. Quando o TeaVM falha, o BuildTools termina com
 *    "COMPILATION FAILED: Failed to run TeaVM! Check log" + System.exit(-1).
 *    O System.exit mata a JVM antes de qualquer stack trace, então a causa
 *    real se perde. O hook de shutdown é registrado ANTES da main (o exit
 *    dispara o hook) e imprime tudo que foi capturado em err/out.
 *
 * 2) MODO TEAWORK. Se o BuildTools falhar, este wrapper refaz **só** a etapa
 *    TeaVM, por fora, com os mesmos argumentos, chamando TeaVMBridge direto.
 *    Assim o erro do TeaVM aparece com stack trace completo e as classes já
 *    compiladas são reaproveitadas (nada de recompilar 2460 arquivos).
 *
 * Uso normal (idêntico à main do BuildTools):
 *   java -cp BuildTools.jar:deps/*:classes KuackCompile -y config.json
 * Uso manual do modo TeaVM (depois de uma falha, com keepTemporaryFiles=true):
 *   java -cp ... KuackCompile --teavm config.json
 */
import java.io.File;
import java.io.OutputStream;
import java.io.PrintStream;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

public final class KuackCompile {

    private static final String TARGET =
            "net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless.CompileLatestClientHeadless";
    private static final String BRIDGE =
            "net.lax1dude.eaglercraft.v1_8.buildtools.task.teavm.TeaVMBridge";

    /** Últimas linhas escritas em err/out, para explicar a falha. */
    private static final List<String> TAIL = new ArrayList<>();

    private static void remember(String line) {
        synchronized (TAIL) {
            TAIL.add(line);
            if (TAIL.size() > 40) {
                TAIL.remove(0);
            }
        }
    }

    /** PrintStream que grava no original e lembra as linhas. */
    private static PrintStream tee(final PrintStream original, final String tag) {
        return new PrintStream(new OutputStream() {
            private final StringBuilder buf = new StringBuilder();

            @Override
            public synchronized void write(int b) {
                original.write(b);
                original.flush();
                if (b == '\n') {
                    String line = buf.toString();
                    buf.setLength(0);
                    remember(tag + line);
                    if ("[stderr] ".equals(tag)) {
                        System.out.print(tag + line + "\n");
                        System.out.flush();
                    }
                } else {
                    buf.append((char) b);
                }
            }
        }, true, StandardCharsets.UTF_8);
    }

    public static void main(String[] args) throws Exception {
        PrintStream realOut = System.out;
        PrintStream realErr = System.err;
        System.setOut(tee(realOut, "[stdout] "));
        System.setErr(tee(realErr, "[stderr] "));

        Runtime.getRuntime().addShutdownHook(new Thread(() -> {
            if (TAIL.isEmpty()) {
                return;
            }
            realOut.println();
            realOut.println("[kuack] ===== últimas linhas capturadas =====");
            synchronized (TAIL) {
                for (String line : TAIL) {
                    realOut.println("[kuack] " + line);
                }
            }
            realOut.println("[kuack] ===== fim =====");
            realOut.flush();
        }));

        realOut.println("[kuack] wrapper ativo; heap máximo: "
                + (Runtime.getRuntime().maxMemory() / (1024 * 1024)) + " MB");
        realOut.println("[kuack] args: " + java.util.Arrays.toString(args));

        if (args.length >= 1 && "--teavm".equals(args[0])) {
            teavmOnly(realOut, args.length > 1 ? args[1] : null);
            return;
        }

        try {
            Class<?> cls = Class.forName(TARGET);
            Method main = cls.getMethod("main", String[].class);
            main.invoke(null, (Object) args);
        } catch (InvocationTargetException ite) {
            printChain(realOut, ite.getCause(), "falha ao chamar o BuildTools");
            System.exit(1);
        } catch (Throwable t) {
            printChain(realOut, t, "não consegui chamar " + TARGET);
            System.exit(2);
        }
    }

    /**
     * Refaz só a etapa TeaVM com os mesmos argumentos do BuildTools, a partir
     * do config.json. Precisa de keepTemporaryFiles=true para as classes já
     * estarem em <temporaryDirectory>/classes.
     */
    private static void teavmOnly(PrintStream out, String configPath)
            throws Exception {
        out.println("[kuack] modo TeaVM isolado; config: " + configPath);
        if (configPath == null) {
            throw new IllegalArgumentException("--teavm exige o caminho do config.json");
        }
        String json = new String(Files.readAllBytes(new File(configPath).toPath()),
                StandardCharsets.UTF_8);
        String tmp = extract(json, "temporaryDirectory");
        String dist = extract(json, "outputDirectory");
        String maven = extract(json, "mavenLocal");
        boolean minifying = !json.contains("\"minifying\": false");

        File classes = new File(new File(tmp), "classes");
        if (!classes.isDirectory()) {
            throw new IllegalStateException(
                    "classes compiladas não encontradas em " + classes
                            + " (use keepTemporaryFiles=true)");
        }

        // os jars do TeaVM ficam em mavenLocal; a lista oficial vem de
        // TeaVMBinaries, que precisa ser inicializada (senão os File ficam null
        // e o classpath quebra)
        Class<?> binaries = Class.forName(
                "net.lax1dude.eaglercraft.v1_8.buildtools.gui.TeaVMBinaries");
        binaries.getMethod("loadFromDirectory", File.class)
                .invoke(null, new File(maven));
        out.println("[kuack] TeaVMBinaries carregado de " + maven);
        java.util.zip.ZipFile probe = null;
        for (File jar : new File(maven).listFiles(
                (dir, name) -> name.endsWith(".jar"))) {
            try {
                probe = new java.util.zip.ZipFile(jar);
                probe.size();
                out.println("[kuack] jar ok: " + jar.getName() + " ("
                        + jar.length() + " bytes, " + probe.size() + " entradas)");
            } catch (Exception bad) {
                out.println("[kuack] JAR CORROMPIDO: " + jar.getName() + " ("
                        + jar.length() + " bytes) -> " + bad);
            } finally {
                if (probe != null) {
                    probe.close();
                    probe = null;
                }
            }
        }
        // o jar do bridge vem da propriedade -Deaglercraft.TeaVMBridge
        Object bridgeLoaded = binaries.getMethod("tryLoadTeaVMBridge").invoke(null);
        out.println("[kuack] TeaVMBridge localizado: " + bridgeLoaded);

        File[] compilerCp = (File[]) binaries.getMethod(
                "getTeaVMCompilerClasspath").invoke(null);
        List<String> cp = new ArrayList<>();
        cp.add(classes.getAbsolutePath());
        for (File jar : compilerCp) {
            if (jar == null) {
                throw new IllegalStateException(
                        "TeaVMBinaries devolveu entrada nula (jar não baixado em "
                                + maven + ")");
            }
            cp.add(jar.getAbsolutePath());
            out.println("[kuack] cp: " + jar.getName());
        }

        Map<String, Object> options = new HashMap<>();
        options.put("classPathEntries", cp);
        options.put("entryPointName", "main");
        options.put("mainClass",
                "net.lax1dude.eaglercraft.v1_8.internal.teavm.MainClass");
        options.put("minifying", minifying);
        options.put("optimizationLevel", "ADVANCED");
        options.put("targetDirectory", dist);
        options.put("generateSourceMaps", false);
        options.put("targetFileName", "classes.js");

        out.println("[kuack] chamando TeaVMBridge.compileTeaVM com "
                + cp.size() + " entradas de classpath");
        Class<?> bridge = Class.forName(BRIDGE);
        Method compile = bridge.getMethod("compileTeaVM", Map.class);
        try {
            Object ok = compile.invoke(null, options);
            out.println("[kuack] TeaVM isolado terminou: " + ok);
        } catch (InvocationTargetException ite) {
            printChain(out, ite.getCause(), "falha do TeaVM (isolado)");
            System.exit(3);
        }
    }

    private static String extract(String json, String key) {
        int idx = json.indexOf("\"" + key + "\"");
        if (idx < 0) {
            throw new IllegalArgumentException("config sem \"" + key + "\"");
        }
        int colon = json.indexOf(':', idx);
        int start = json.indexOf('"', colon) + 1;
        int end = json.indexOf('"', start);
        return json.substring(start, end);
    }

    private static void printChain(PrintStream out, Throwable cause, String what) {
        out.println("[kuack] ===== " + what + " =====");
        int depth = 0;
        for (Throwable t = cause; t != null && depth < 10; t = t.getCause(), depth++) {
            out.println("[kuack] causa nível " + depth + ": "
                    + t.getClass().getName() + ": " + t.getMessage());
            out.println("[kuack] CAUSA: " + t.getClass().getName()
                    + " -> " + t.getMessage());
            for (StackTraceElement el : t.getStackTrace()) {
                out.println("[kuack]     at " + el);
            }
        }
        out.println("[kuack] ===== fim =====");
        out.flush();
    }
}
