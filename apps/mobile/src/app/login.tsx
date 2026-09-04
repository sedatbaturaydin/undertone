/**
 * Giriş ekranı.
 *
 * YENİDEN TASARLANMIYOR (spec: arayuz-yenileme §4.6), yalnızca tema token'larına
 * geçiyor: eski hex paletiyle kalsa koyu temada bozuk görünürdü.
 */

import { Redirect } from 'expo-router';
import { useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { StyleSheet, Text, TextInput, View } from 'react-native';

import { useGradientOrigin } from '@/components/Gradient';
import { Mascot } from '@/components/Mascot';
import { Button } from '@/components/ui/Button';
import { authErrorKey, useAuth } from '@/lib/auth';
import { useT, type TxKey } from '@/lib/i18n';
import { isSupabaseConfigured } from '@/lib/supabase';
import { useTheme } from '@/theme/ThemeProvider';
import { radius, space } from '@/theme/tokens';
import { type } from '@/theme/typography';

interface FormValues {
  email: string;
  password: string;
}

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export default function LoginScreen() {
  useGradientOrigin('top');
  const session = useAuth((s) => s.session);
  const signIn = useAuth((s) => s.signIn);
  const signUp = useAuth((s) => s.signUp);
  const { palette } = useTheme();

  const { t } = useT();
  const [mode, setMode] = useState<'signIn' | 'signUp'>('signIn');
  // Metin değil ANAHTAR tutuluyor: çeviri render sırasında yapılıyor, yani
  // kullanıcı bu arada dili değiştirirse hata bayat dilde kalmıyor.
  const [serverError, setServerError] = useState<TxKey | null>(null);
  // Odaklanmış alanın adı. Tarayıcının kendi halkası kapatıldığı için (aşağıda,
  // `outlineColor`) yerine TEMAYA ait bir gösterge gerekiyor: klavyeyle gezen
  // kullanıcı nerede olduğunu görmeli (R-32).
  const [focused, setFocused] = useState<keyof FormValues | null>(null);

  const {
    control,
    handleSubmit,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({ defaultValues: { email: '', password: '' } });

  if (session) {
    return <Redirect href="/" />;
  }

  const onSubmit = async ({ email, password }: FormValues) => {
    setServerError(null);
    try {
      if (mode === 'signIn') {
        await signIn(email.trim(), password);
      } else {
        await signUp(email.trim(), password);
      }
    } catch (error) {
      setServerError(authErrorKey(error));
    }
  };

  const inputStyle = (field: keyof FormValues) => [
    type.bodyL,
    styles.input,
    {
      color: palette.text,
      // `borderStrong`, `border` DEĞİL: bir girdi alanının kenarı o alanın nerede
      // olduğunu söyleyen tek şey, yani zemine karşı 3:1 tutmak zorunda
      // (WCAG 1.4.11). Kart ayırıcısı tonu bunun için fazla soluk.
      // Odakta `text`: aynı kenar koyulaşıyor. Kalınlık DEĞİŞMİYOR (1 kalıyor):
      // 1px'lik bir kalınlaşma içeriği bir piksel kaydırıyor ve odak göstergesi
      // sayfayı zıplatmamalı. Renk değişimi tek başına 4,5 kat kontrast atlıyor.
      borderColor: focused === field ? palette.text : palette.borderStrong,
      backgroundColor: palette.surface,
    },
  ];

  return (
    <View style={styles.root}>
      <View style={styles.container}>
        {/* Uygulamayla ilk karsilasma: maskot burada buyuk. */}
        <View style={styles.mascot}>
          <Mascot size={132} variant="detailed" />
        </View>
        <Text style={[type.display, styles.centered, { color: palette.text }]}>undertone</Text>
        <Text style={[type.body, styles.subtitle, { color: palette.textMuted }]}>
          {t('login.subtitle')}
        </Text>

        {!isSupabaseConfigured && (
          <Text style={[type.small, styles.centered, { color: palette.danger }]}>
            {t('login.supabaseMissing')}
          </Text>
        )}

        <Controller
          control={control}
          name="email"
          rules={{
            required: t('login.emailRequired'),
            pattern: { value: EMAIL_PATTERN, message: t('login.emailInvalid') },
          }}
          render={({ field: { onChange, onBlur, value } }) => (
            <TextInput
              style={inputStyle('email')}
              onFocus={() => setFocused('email')}
              placeholder={t('login.email')}
              placeholderTextColor={palette.textFaint}
              autoCapitalize="none"
              autoComplete="email"
              keyboardType="email-address"
              value={value}
              onChangeText={onChange}
              onBlur={() => {
                setFocused(null);
                onBlur();
              }}
            />
          )}
        />
        {errors.email && (
          <Text style={[type.small, { color: palette.danger }]}>{errors.email.message}</Text>
        )}

        <Controller
          control={control}
          name="password"
          rules={{
            required: t('login.passwordRequired'),
            minLength: { value: 8, message: t('login.passwordShort') },
          }}
          render={({ field: { onChange, onBlur, value } }) => (
            <TextInput
              style={inputStyle('password')}
              onFocus={() => setFocused('password')}
              placeholder={t('login.password')}
              placeholderTextColor={palette.textFaint}
              autoCapitalize="none"
              autoComplete={mode === 'signIn' ? 'current-password' : 'new-password'}
              secureTextEntry
              value={value}
              onChangeText={onChange}
              onBlur={() => {
                setFocused(null);
                onBlur();
              }}
            />
          )}
        />
        {errors.password && (
          <Text style={[type.small, { color: palette.danger }]}>{errors.password.message}</Text>
        )}

        {serverError !== null && (
          <Text style={[type.small, styles.centered, { color: palette.danger }]}>
            {t(serverError)}
          </Text>
        )}

        <Button
          label={mode === 'signIn' ? t('login.signIn') : t('login.signUp')}
          loading={isSubmitting}
          onPress={handleSubmit(onSubmit)}
          style={styles.submit}
        />

        <Button
          variant="outline"
          label={mode === 'signIn' ? t('login.toSignUp') : t('login.toSignIn')}
          onPress={() => {
            setServerError(null);
            setMode(mode === 'signIn' ? 'signUp' : 'signIn');
          }}
        />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  root: { flex: 1 },
  container: { flex: 1, justifyContent: 'center', padding: space.xl, gap: space.md },
  centered: { textAlign: 'center' },
  mascot: { alignItems: 'center' },
  subtitle: { textAlign: 'center', marginBottom: space.md },
  // Tarayıcının odak halkası kapalı; yerine kenar koyulaşıyor (bkz. `inputStyle`).
  // `outlineWidth: 0` tek başına yetmiyor: Chrome'un `auto` halkası genişlikten
  // bağımsız çiziliyor (2026-09-04'te tarayıcıda ölçüldü). `outlineStyle: 'none'`
  // RN tiplerinde yok, o yüzden halka saydam renkle kapatılıyor.
  input: {
    outlineWidth: 0,
    outlineColor: 'transparent',
    borderWidth: 1,
    borderRadius: radius.md,
    padding: space.lg,
  },
  submit: { marginTop: space.sm },
});
