# Diagnóstico do wrapper

```
[kuack] wrapper ativo; heap máximo: 3996 MB
[kuack] args: [-y, /nonexistent.json]

Launching client compiler...
Copyright (c) 2022-2023 lax1dude

Loading config file: /nonexistent.json

java.io.FileNotFoundException: /nonexistent.json (No such file or directory)
[stderr] java.io.FileNotFoundException: /nonexistent.json (No such file or directory)
	at java.base/java.io.FileInputStream.open0(Native Method)
[stderr] 	at java.base/java.io.FileInputStream.open0(Native Method)
	at java.base/java.io.FileInputStream.open(FileInputStream.java:216)
[stderr] 	at java.base/java.io.FileInputStream.open(FileInputStream.java:216)
	at java.base/java.io.FileInputStream.<init>(FileInputStream.java:157)
[stderr] 	at java.base/java.io.FileInputStream.<init>(FileInputStream.java:157)
	at org.apache.commons.io.FileUtils.openInputStream(FileUtils.java:2388)
[stderr] 	at org.apache.commons.io.FileUtils.openInputStream(FileUtils.java:2388)
	at org.apache.commons.io.FileUtils.readFileToString(FileUtils.java:2506)
[stderr] 	at org.apache.commons.io.FileUtils.readFileToString(FileUtils.java:2506)
	at net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless.CompileLatestClientHeadless.main(CompileLatestClientHeadless.java:86)
[stderr] 	at net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless.CompileLatestClientHeadless.main(CompileLatestClientHeadless.java:86)
	at java.base/jdk.internal.reflect.NativeMethodAccessorImpl.invoke0(Native Method)
[stderr] 	at java.base/jdk.internal.reflect.NativeMethodAccessorImpl.invoke0(Native Method)
	at java.base/jdk.internal.reflect.NativeMethodAccessorImpl.invoke(NativeMethodAccessorImpl.java:77)
[stderr] 	at java.base/jdk.internal.reflect.NativeMethodAccessorImpl.invoke(NativeMethodAccessorImpl.java:77)
	at java.base/jdk.internal.reflect.DelegatingMethodAccessorImpl.invoke(DelegatingMethodAccessorImpl.java:43)
[stderr] 	at java.base/jdk.internal.reflect.DelegatingMethodAccessorImpl.invoke(DelegatingMethodAccessorImpl.java:43)
	at java.base/java.lang.reflect.Method.invoke(Method.java:569)
[stderr] 	at java.base/java.lang.reflect.Method.invoke(Method.java:569)
	at KuackCompile.main(KuackCompile.java:110)
[stderr] 	at KuackCompile.main(KuackCompile.java:110)

[stderr] 
ERROR: File '/nonexistent.json' does not exist!
[stderr] ERROR: File '/nonexistent.json' does not exist!

[stderr] 

[kuack] ===== últimas linhas capturadas =====
[kuack] [stdout] 
[kuack] [stdout] Launching client compiler...
[kuack] [stdout] Copyright (c) 2022-2023 lax1dude
[kuack] [stdout] 
[kuack] [stdout] Loading config file: /nonexistent.json
[kuack] [stdout] 
[kuack] [stderr] java.io.FileNotFoundException: /nonexistent.json (No such file or directory)
[kuack] [stdout] [stderr] java.io.FileNotFoundException: /nonexistent.json (No such file or directory)
[kuack] [stderr] 	at java.base/java.io.FileInputStream.open0(Native Method)
[kuack] [stdout] [stderr] 	at java.base/java.io.FileInputStream.open0(Native Method)
[kuack] [stderr] 	at java.base/java.io.FileInputStream.open(FileInputStream.java:216)
[kuack] [stdout] [stderr] 	at java.base/java.io.FileInputStream.open(FileInputStream.java:216)
[kuack] [stderr] 	at java.base/java.io.FileInputStream.<init>(FileInputStream.java:157)
[kuack] [stdout] [stderr] 	at java.base/java.io.FileInputStream.<init>(FileInputStream.java:157)
[kuack] [stderr] 	at org.apache.commons.io.FileUtils.openInputStream(FileUtils.java:2388)
[kuack] [stdout] [stderr] 	at org.apache.commons.io.FileUtils.openInputStream(FileUtils.java:2388)
[kuack] [stderr] 	at org.apache.commons.io.FileUtils.readFileToString(FileUtils.java:2506)
[kuack] [stdout] [stderr] 	at org.apache.commons.io.FileUtils.readFileToString(FileUtils.java:2506)
[kuack] [stderr] 	at net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless.CompileLatestClientHeadless.main(CompileLatestClientHeadless.java:86)
[kuack] [stdout] [stderr] 	at net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless.CompileLatestClientHeadless.main(CompileLatestClientHeadless.java:86)
[kuack] [stderr] 	at java.base/jdk.internal.reflect.NativeMethodAccessorImpl.invoke0(Native Method)
[kuack] [stdout] [stderr] 	at java.base/jdk.internal.reflect.NativeMethodAccessorImpl.invoke0(Native Method)
[kuack] [stderr] 	at java.base/jdk.internal.reflect.NativeMethodAccessorImpl.invoke(NativeMethodAccessorImpl.java:77)
[kuack] [stdout] [stderr] 	at java.base/jdk.internal.reflect.NativeMethodAccessorImpl.invoke(NativeMethodAccessorImpl.java:77)
[kuack] [stderr] 	at java.base/jdk.internal.reflect.DelegatingMethodAccessorImpl.invoke(DelegatingMethodAccessorImpl.java:43)
[kuack] [stdout] [stderr] 	at java.base/jdk.internal.reflect.DelegatingMethodAccessorImpl.invoke(DelegatingMethodAccessorImpl.java:43)
[kuack] [stderr] 	at java.base/java.lang.reflect.Method.invoke(Method.java:569)
[kuack] [stdout] [stderr] 	at java.base/java.lang.reflect.Method.invoke(Method.java:569)
[kuack] [stderr] 	at KuackCompile.main(KuackCompile.java:110)
[kuack] [stdout] [stderr] 	at KuackCompile.main(KuackCompile.java:110)
[kuack] [stderr] 
[kuack] [stdout] [stderr] 
[kuack] [stderr] ERROR: File '/nonexistent.json' does not exist!
[kuack] [stdout] [stderr] ERROR: File '/nonexistent.json' does not exist!
[kuack] [stderr] 
[kuack] [stdout] [stderr] 
[kuack] ===== fim =====
```
