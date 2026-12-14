import java.io.File;

import net.lax1dude.eaglercraft.v1_8.buildtools.task.init.DecompileMinecraft;
import net.lax1dude.eaglercraft.v1_8.buildtools.task.init.InitMCP;

/**
 * Driver minimo para rodar a MESMA decompilacao do CompileLatestClientHeadless
 * (InitMCP + DecompileMinecraft) fora do fluxo de compile, para que o
 * Kuack-multi possa aplicar os patches tematicos sobre o fonte baseline
 * ANTES do javac.
 *
 * Uso (CWD = arvore do frame, onde fica patches/minecraft):
 *   java -cp BuildTools.jar:deps/*:driver DecompileDriver \
 *        <mcp918.zip> <mcpDataDir> <minecraftJar> <outDir> [assetsIndex.json]
 *
 * Critério de sucesso: <outDir>/minecraft_src_javadoc.jar existe (fonte
 * decompilada + formatada + patches .edit do frame aplicados + javadoc com
 * comentários MCP, enumImport e transformações GL — writeJavaDoc=true, a
 * mesma receita do InitTask oficial). Os passos de recursos
 * (LoadResources/patches/resources) não são necessários para o caminho
 * frame — o compile embutido reempacota sources/resources — por isso o exit
 * code só exige o jar de fonte.
 */
public class DecompileDriver {
	public static void main(String[] args) throws Throwable {
		if (args.length < 4) {
			System.err.println("usage: DecompileDriver <mcpZip> <mcpDataDir> <minecraftJar> <outDir> [assetsIndex]");
			System.exit(64);
		}
		File mcpZip = new File(args[0]);
		File mcpData = new File(args[1]);
		File jar = new File(args[2]);
		File out = new File(args[3]);
		File assets = args.length > 4 ? new File(args[4]) : null;
		if (!mcpZip.isFile()) {
			System.err.println("mcp zip ausente: " + mcpZip);
			System.exit(65);
		}
		if (!jar.isFile()) {
			System.err.println("minecraft jar ausente: " + jar);
			System.exit(66);
		}
		if (!out.isDirectory() && !out.mkdirs()) {
			System.err.println("nao criou outDir: " + out);
			System.exit(67);
		}
		if (!mcpData.isDirectory() && !mcpData.mkdirs()) {
			System.err.println("nao criou mcpDataDir: " + mcpData);
			System.exit(68);
		}
		if (!InitMCP.initTask(mcpZip, mcpData)) {
			System.err.println("InitMCP falhou");
			System.exit(1);
		}
		boolean ok = false;
		try {
			ok = DecompileMinecraft.decompileMinecraft(mcpData, jar, out, assets, true);
		} catch (Throwable t) {
			t.printStackTrace();
		}
		File srcJar = new File(out, "minecraft_src_javadoc.jar");
		System.out.println("[driver] decompileMinecraft ok=" + ok + " fonte=" + srcJar.isFile()
				+ " (" + srcJar.length() + " bytes)");
		if (!srcJar.isFile()) {
			System.err.println("minecraft_src_javadoc.jar nao foi gerado");
			System.exit(2);
		}
		// exit 0 com a fonte pronta (recursos podem ter falhado; nao usados no caminho frame)
	}
}
