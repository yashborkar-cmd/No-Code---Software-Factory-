// Fake unsafe sample for the M02 safety scan. Never executed.
package com.acme;

public class Runner {
    public void run(String input) throws Exception {
        Runtime.getRuntime().exec(input);                           // java_runtime_exec
        new ProcessBuilder("sh", "-c", input).start();              // java_process_builder
        java.nio.file.Files.readString(java.nio.file.Path.of("C:\\Windows\\win.ini")); // absolute_path
    }

    private static final String KEY = "AKIAIOSFODNN7EXAMPLE";      // secret
}
