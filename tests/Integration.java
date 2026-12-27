import aethra.licensing.*;
import javax.crypto.KeyGenerator;
import javax.crypto.AEADBadTagException;
import java.net.URI;
import java.nio.file.*;
import java.security.*;
import java.security.spec.X509EncodedKeySpec;
import java.util.Arrays;

public class Integration {
    private static PublicKey key(Path file) throws Exception {
        return KeyFactory.getInstance("Ed25519").generatePublic(new X509EncodedKeySpec(Files.readAllBytes(file)));
    }

    public static void main(String[] args) throws Exception {
        Path dir = Path.of(args[0]);
        String pair = Files.readString(dir.resolve("pair"));
        String lid = pair.substring(0, 43);
        var aes = KeyGenerator.getInstance("AES");
        aes.init(256);
        var wrapper = aes.generateKey();
        var device = KeyPairGenerator.getInstance("Ed25519").generateKeyPair();
        byte[] sealed = DeviceVault.seal(wrapper, lid, device);
        var restored = DeviceVault.open(wrapper, lid, sealed);
        if (!device.getPrivate().equals(restored.getPrivate())) throw new AssertionError("Vault mismatch");
        sealed[21] ^= 1;
        try {
            DeviceVault.open(wrapper, lid, sealed);
            throw new AssertionError("Accepted modified vault");
        } catch (AEADBadTagException expected) { }
        try (var client = new LicenseClient(URI.create(args[1]), key(dir.resolve("issuer.der")),
                                             7, lid, restored, "test-device")) {
            client.start(pair);
            if (!client.active() || !Arrays.equals(client.premium(), Files.readAllBytes(dir.resolve("premium.zip")))) {
                throw new AssertionError("No online entitlement");
            }
        }
        PublicKey releaseKey = key(dir.resolve("release.der"));
        byte[] pin = MessageDigest.getInstance("SHA-256").digest(Files.readAllBytes(dir.resolve("cert.der")));
        String manifest = Files.readString(dir.resolve("manifest"));
        Path jar = dir.resolve("client.jar");
        if (UpdateVerifier.verify(jar, manifest, releaseKey, pin, 6, 6) != 7) throw new AssertionError();
        try {
            UpdateVerifier.verify(jar, manifest, releaseKey, pin, 6, 8);
            throw new AssertionError("Rollback accepted");
        } catch (SecurityException expected) { }
        try {
            UpdateVerifier.verify(jar, manifest, releaseKey, new byte[32], 6, 6);
            throw new AssertionError("Unpinned signer accepted");
        } catch (SecurityException expected) { }
        Files.write(jar, new byte[]{1}, StandardOpenOption.APPEND);
        try {
            UpdateVerifier.verify(jar, manifest, releaseKey, pin, 6, 6);
            throw new AssertionError("Tampered JAR accepted");
        } catch (SecurityException expected) { }
        System.out.println("Java pairing, lease, premium access, vault, JAR pin and rollback checks passed");
    }
}
