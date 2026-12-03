# Diagnóstico do wrapper

```
[kuack] wrapper de diagnóstico ativo; alvo: net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless.CompileLatestClientHeadless
[kuack] heap máximo: 3996 MB

Launching client compiler...
Copyright (c) 2022-2023 lax1dude

Loading config file: /nonexistent.json

java.io.FileNotFoundException: /nonexistent.json (No such file or directory)
[stderr] java.io.FileNotFoundException: /nonexistent.json (No such file or directory)	at java.base/java.io.FileInputStream.open0(Native Method)
[stderr] 	at java.base/java.io.FileInputStream.open0(Native Method)	at java.base/java.io.FileInputStream.open(FileInputStream.java:216)
[stderr] 	at java.base/java.io.FileInputStream.open(FileInputStream.java:216)	at java.base/java.io.FileInputStream.<init>(FileInputStream.java:157)
[stderr] 	at java.base/java.io.FileInputStream.<init>(FileInputStream.java:157)	at org.apache.commons.io.FileUtils.openInputStream(FileUtils.java:2388)
[stderr] 	at org.apache.commons.io.FileUtils.openInputStream(FileUtils.java:2388)	at org.apache.commons.io.FileUtils.readFileToString(FileUtils.java:2506)
[stderr] 	at org.apache.commons.io.FileUtils.readFileToString(FileUtils.java:2506)	at net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless.CompileLatestClientHeadless.main(CompileLatestClientHeadless.java:86)
[stderr] 	at net.lax1dude.eaglercraft.v1_8.buildtools.gui.headless.CompileLatestClientHeadless.main(CompileLatestClientHeadless.java:86)	at java.base/jdk.internal.reflect.NativeMethodAccessorImpl.invoke0(Native Method)
[stderr] 	at java.base/jdk.internal.reflect.NativeMethodAccessorImpl.invoke0(Native Method)	at java.base/jdk.internal.reflect.NativeMethodAccessorImpl.invoke(NativeMethodAccessorImpl.java:77)
[stderr] 	at java.base/jdk.internal.reflect.NativeMethodAccessorImpl.invoke(NativeMethodAccessorImpl.java:77)	at java.base/jdk.internal.reflect.DelegatingMethodAccessorImpl.invoke(DelegatingMethodAccessorImpl.java:43)
[stderr] 	at java.base/jdk.internal.reflect.DelegatingMethodAccessorImpl.invoke(DelegatingMethodAccessorImpl.java:43)	at java.base/java.lang.reflect.Method.invoke(Method.java:569)
[stderr] 	at java.base/java.lang.reflect.Method.invoke(Method.java:569)	at KuackCompile.main(KuackCompile.java:50)
[stderr] 	at KuackCompile.main(KuackCompile.java:50)
[stderr] ERROR: File '/nonexistent.json' does not exist!
[stderr] ERROR: File '/nonexistent.json' does not exist!
[stderr] ```
