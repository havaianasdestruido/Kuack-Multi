/*
 * Wrapper de diagnóstico para o CompileLatestClientHeadless do Kuack-1.8.
 *
 * Por que existe: quando o TeaVM falha, o BuildTools imprime só
 * "COMPILATION FAILED: Failed to run TeaVM! Check log" — o erro real fica na
 * causa da exceção e não vai para o stdout/stderr de forma confiável. Este
 * wrapper chama a main por reflexão e imprime a cadeia completa de causas com
 * stack trace.
 *
 * Compilado no CI (javac do runner) e executado no lugar da main original:
 *   java -cp buildtools/BuildTools.jar:deps/*:tools/java-classes KuackCompile \
 *        -y build-config.json
 *
 * Modo de uso idêntico ao da main original; o exit code é o dela.
 */
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;

public final class KuackCompile {

    private static final String TARGET =
            "net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless.CompileLatestClientHeadless";

    public static void main(String[] args) {
        System.out.println("[kuack] wrapper de diagnóstico ativo; alvo: " + TARGET);
        System.out.println("[kuack] heap máximo: "
                + (Runtime.getRuntime().maxMemory() / (1024 * 1024)) + " MB");
        // o BuildTools imprime o erro de verdade em stderr; se o harness do
        // Actions não propagar stderr para o log, duplicamos em stdout
        final java.io.PrintStream originalErr = System.err;
        System.setErr(new java.io.PrintStream(new java.io.OutputStream() {
            private final StringBuilder line = new StringBuilder();

            @Override
            public synchronized void write(int b) {
                originalErr.write(b);
                originalErr.flush();
                if (b == '\n') {
                    System.out.print("[stderr] " + line);
                    System.out.flush();
                    line.setLength(0);
                } else {
                    line.append((char) b);
                }
            }
        }, true));
        try {
            Class<?> cls = Class.forName(TARGET);
            Method main = cls.getMethod("main", String[].class);
            main.invoke(null, (Object) args);
        } catch (InvocationTargetException ite) {
            Throwable cause = ite.getCause();
            System.out.println("[kuack] ===== FALHA DO BUILDTOOLS =====");
            int depth = 0;
            for (Throwable t = cause; t != null && depth < 8; t = t.getCause(), depth++) {
                System.out.println("[kuack] causa nível " + depth + ": "
                        + t.getClass().getName() + ": " + t.getMessage());
                StackTraceElement[] trace = t.getStackTrace();
                int shown = 0;
                for (StackTraceElement el : trace) {
                    if (shown++ >= 25) {
                        System.out.println("[kuack]     ...");
                        break;
                    }
                    System.out.println("[kuack]     at " + el);
                }
            }
            System.out.println("[kuack] ===== fim da falha =====");
            System.exit(1);
        } catch (Throwable t) {
            System.out.println("[kuack] não consegui chamar " + TARGET + ": " + t);
            t.printStackTrace();
            System.exit(2);
        }
    }
}
