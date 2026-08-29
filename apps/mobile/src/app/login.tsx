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
import { translateAuthError, useAuth } from '@/lib/auth';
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

  const [mode, setMode] = useState<'signIn' | 'signUp'>('signIn');
  const [serverError, setServerError] = useState<string | null>(null);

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
      setServerError(translateAuthError(error));
    }
  };

  const inputStyle = [
    type.bodyL,
    styles.input,
    { color: palette.text, borderColor: palette.border, backgroundColor: palette.surface },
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
          Dinlediklerini ve o anki ruh hâlini birleştiren kişisel playlistler.
        </Text>

        {!isSupabaseConfigured && (
          <Text style={[type.small, styles.centered, { color: palette.danger }]}>
            Supabase yapılandırılmamış. apps/mobile/.env dosyasını oluştur.
          </Text>
        )}

        <Controller
          control={control}
          name="email"
          rules={{
            required: 'E-posta gerekli',
            pattern: { value: EMAIL_PATTERN, message: 'Geçerli bir e-posta gir' },
          }}
          render={({ field: { onChange, onBlur, value } }) => (
            <TextInput
              style={inputStyle}
              placeholder="E-posta"
              placeholderTextColor={palette.textFaint}
              autoCapitalize="none"
              autoComplete="email"
              keyboardType="email-address"
              value={value}
              onChangeText={onChange}
              onBlur={onBlur}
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
            required: 'Şifre gerekli',
            minLength: { value: 8, message: 'Şifre en az 8 karakter olmalı' },
          }}
          render={({ field: { onChange, onBlur, value } }) => (
            <TextInput
              style={inputStyle}
              placeholder="Şifre"
              placeholderTextColor={palette.textFaint}
              autoCapitalize="none"
              autoComplete={mode === 'signIn' ? 'current-password' : 'new-password'}
              secureTextEntry
              value={value}
              onChangeText={onChange}
              onBlur={onBlur}
            />
          )}
        />
        {errors.password && (
          <Text style={[type.small, { color: palette.danger }]}>{errors.password.message}</Text>
        )}

        {serverError !== null && (
          <Text style={[type.small, styles.centered, { color: palette.danger }]}>
            {serverError}
          </Text>
        )}

        <Button
          label={mode === 'signIn' ? 'giriş yap' : 'hesap oluştur'}
          loading={isSubmitting}
          onPress={handleSubmit(onSubmit)}
          style={styles.submit}
        />

        <Button
          variant="outline"
          label={mode === 'signIn' ? 'hesabın yok mu? kayıt ol' : 'hesabın var mı? giriş yap'}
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
  input: {
    borderWidth: 1,
    borderRadius: radius.md,
    padding: space.lg,
  },
  submit: { marginTop: space.sm },
});
