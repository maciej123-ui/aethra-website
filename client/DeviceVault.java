package aethra.licensing;

import javax.crypto.Cipher;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import java.nio.ByteBuffer;
import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.spec.PKCS8EncodedKeySpec;
import java.security.spec.X509EncodedKeySpec;
import java.util.Arrays;

/** The caller must keep the AES-256 wrapping key in the OS credential store. */
public final class DeviceVault {
    private DeviceVault() {}

    private static Cipher cipher(int mode, SecretKey osKey, String lid, byte[] iv)
            throws GeneralSecurityException {
        if (!"AES".equals(osKey.getAlgorithm()) || (osKey.getEncoded() != null && osKey.getEncoded().length != 32)) {
            throw new InvalidKeyException("Requires AES-256");
        }
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        cipher.init(mode, osKey, new GCMParameterSpec(128, iv));
        cipher.updateAAD(("aethra-device-v1:" + lid).getBytes(StandardCharsets.UTF_8));
        return cipher;
    }

    public static byte[] seal(SecretKey osKey, String lid, KeyPair device) throws GeneralSecurityException {
        byte[] iv = new byte[12];
        new SecureRandom().nextBytes(iv);
        byte[] secret = device.getPrivate().getEncoded();
        byte[] pub = device.getPublic().getEncoded();
        var bytes = ByteBuffer.allocate(4 + pub.length + secret.length).putInt(pub.length).put(pub).put(secret);
        try {
            byte[] encrypted = cipher(Cipher.ENCRYPT_MODE, osKey, lid, iv).doFinal(bytes.array());
            return ByteBuffer.allocate(iv.length + encrypted.length).put(iv).put(encrypted).array();
        } finally {
            Arrays.fill(secret, (byte)0);
            Arrays.fill(bytes.array(), (byte)0);
        }
    }

    public static KeyPair open(SecretKey osKey, String lid, byte[] sealed) throws GeneralSecurityException {
        if (sealed.length < 32 || sealed.length > 1024) throw new InvalidKeyException("Invalid vault");
        byte[] plain = cipher(Cipher.DECRYPT_MODE, osKey, lid, Arrays.copyOf(sealed, 12))
            .doFinal(sealed, 12, sealed.length - 12);
        byte[] secret = null;
        try {
            var bytes = ByteBuffer.wrap(plain);
            if (bytes.getInt() != 44) throw new InvalidKeyException("Invalid public key");
            byte[] pub = new byte[44];
            bytes.get(pub);
            secret = new byte[bytes.remaining()];
            bytes.get(secret);
            var factory = KeyFactory.getInstance("Ed25519");
            return new KeyPair(factory.generatePublic(new X509EncodedKeySpec(pub)),
                               factory.generatePrivate(new PKCS8EncodedKeySpec(secret)));
        } finally {
            Arrays.fill(plain, (byte)0);
            if (secret != null) Arrays.fill(secret, (byte)0);
        }
    }
}
