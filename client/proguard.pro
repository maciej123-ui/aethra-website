# Merge with the actual Fabric build's dependencies, entry points and mapping rules.
-dontshrink
-dontoptimize
-keepattributes Signature,InnerClasses,EnclosingMethod,*Annotation*,Record,Exceptions
-keep public class * implements net.fabricmc.api.ModInitializer { public *; }
-keep public class * implements net.fabricmc.api.ClientModInitializer { public *; }
-keep @org.spongepowered.asm.mixin.Mixin class * { *; }
-keepclasseswithmembernames class * { native <methods>; }
