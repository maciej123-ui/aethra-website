package aethra.licensing;

import java.io.*;
import java.nio.file.*;
import java.security.*;
import java.security.cert.X509Certificate;
import java.time.Instant;
import java.util.*;
import java.util.jar.JarFile;

/** Verify a private staging file before an atomic install. Pins come from the trusted launcher. */
public final class UpdateVerifier {
    private UpdateVerifier() {}

    public static int verify(Path jar, String manifest, PublicKey releaseKey, byte[] pinnedCertificateSha256,
                             int installedBuild, int highestAcceptedBuild) throws Exception {
        String[] parts = LicenseClient.verify(manifest, releaseKey, 5);
        int build = Integer.parseInt(parts[1]);
        int minimum = Integer.parseInt(parts[2]);
        long expires = Long.parseLong(parts[3]);
        if (!"update1".equals(parts[0]) || minimum < 1 || build < minimum
                || build < Math.max(installedBuild, highestAcceptedBuild)
                || expires <= Instant.now().getEpochSecond()) {
            throw new SecurityException("Invalid, expired or outdated release");
        }
        var sha = MessageDigest.getInstance("SHA-256");
        try (InputStream input = new DigestInputStream(Files.newInputStream(jar), sha)) {
            input.transferTo(OutputStream.nullOutputStream());
        }
        if (!MessageDigest.isEqual(sha.digest(), Base64.getUrlDecoder().decode(parts[4]))) {
            throw new SecurityException("JAR digest mismatch");
        }
        Set<String> names = new HashSet<>();
        boolean hasClass = false;
        try (var file = new JarFile(jar.toFile(), true)) {
            var entries = file.entries();
            while (entries.hasMoreElements()) {
                var entry = entries.nextElement();
                String name = entry.getName();
                if (!names.add(name)) throw new SecurityException("Duplicate JAR entry");
                if (entry.isDirectory() || name.matches("(?i)META-INF/(MANIFEST\\.MF|[^/]+\\.(SF|RSA|DSA|EC))")) {
                    continue;
                }
                // The JVM verifies each signature while consuming the entire entry.
                try (var in = file.getInputStream(entry)) {
                    in.transferTo(OutputStream.nullOutputStream());
                }
                CodeSigner[] signers = entry.getCodeSigners();
                if (signers == null || signers.length != 1) throw new SecurityException("Missing or unexpected signer");
                var certificate = (X509Certificate) signers[0].getSignerCertPath().getCertificates().getFirst();
                if (!MessageDigest.isEqual(sha.digest(certificate.getEncoded()), pinnedCertificateSha256)) {
                    throw new SecurityException("Unknown JAR signer");
                }
                certificate.checkValidity();
                hasClass |= name.endsWith(".class");
            }
        }
        if (!hasClass) throw new SecurityException("No signed Java code");
        return build;
    }
}
