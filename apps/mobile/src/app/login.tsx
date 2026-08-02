import { Redirect } from 'expo-router';
import { useState } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { ActivityIndicator, Pressable, StyleSheet, Text, TextInput, View } from 'react-native';

import { translateAuthError, useAuth } from '@/lib/auth';
import { isSupabaseConfigured } from '@/lib/supabase';

interface FormValues {
  email: string;
  password: string;
}

const EMAIL_PATTERN = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

export default function LoginScreen() {
  const session = useAuth((s) => s.session);
  const signIn = useAuth((s) => s.signIn);
  const signUp = useAuth((s) => s.signUp);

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

  return (
    <View style={styles.container}>
      <Text style={styles.title}>theneedledrop</Text>
      <Text style={styles.subtitle}>
        Dinlediklerini ve o anki ruh hâlini birleştiren kişisel playlistler.
      </Text>

      {!isSupabaseConfigured && (
        <Text style={styles.error}>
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
            style={styles.input}
            placeholder="E-posta"
            placeholderTextColor="#9aa0a6"
            autoCapitalize="none"
            autoComplete="email"
            keyboardType="email-address"
            value={value}
            onChangeText={onChange}
            onBlur={onBlur}
          />
        )}
      />
      {errors.email && <Text style={styles.fieldError}>{errors.email.message}</Text>}

      <Controller
        control={control}
        name="password"
        rules={{
          required: 'Şifre gerekli',
          minLength: { value: 8, message: 'Şifre en az 8 karakter olmalı' },
        }}
        render={({ field: { onChange, onBlur, value } }) => (
          <TextInput
            style={styles.input}
            placeholder="Şifre"
            placeholderTextColor="#9aa0a6"
            autoCapitalize="none"
            autoComplete={mode === 'signIn' ? 'current-password' : 'new-password'}
            secureTextEntry
            value={value}
            onChangeText={onChange}
            onBlur={onBlur}
          />
        )}
      />
      {errors.password && <Text style={styles.fieldError}>{errors.password.message}</Text>}

      {serverError && <Text style={styles.error}>{serverError}</Text>}

      <Pressable
        style={[styles.button, isSubmitting && styles.buttonDisabled]}
        disabled={isSubmitting}
        onPress={handleSubmit(onSubmit)}
      >
        {isSubmitting ? (
          <ActivityIndicator color="#fff" />
        ) : (
          <Text style={styles.buttonText}>{mode === 'signIn' ? 'Giriş yap' : 'Hesap oluştur'}</Text>
        )}
      </Pressable>

      <Pressable
        onPress={() => {
          setServerError(null);
          setMode(mode === 'signIn' ? 'signUp' : 'signIn');
        }}
      >
        <Text style={styles.switchText}>
          {mode === 'signIn' ? 'Hesabın yok mu? Kayıt ol' : 'Hesabın var mı? Giriş yap'}
        </Text>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, justifyContent: 'center', padding: 24, gap: 12 },
  title: { fontSize: 32, fontWeight: '800', textAlign: 'center' },
  subtitle: { fontSize: 16, color: '#57606a', textAlign: 'center', marginBottom: 12 },
  input: {
    borderWidth: 1,
    borderColor: '#d0d7de',
    borderRadius: 12,
    padding: 14,
    fontSize: 16,
  },
  button: {
    backgroundColor: '#1f6feb',
    paddingVertical: 16,
    borderRadius: 12,
    alignItems: 'center',
    marginTop: 8,
  },
  buttonDisabled: { opacity: 0.5 },
  buttonText: { color: '#fff', fontWeight: '700', fontSize: 16 },
  switchText: { color: '#1f6feb', textAlign: 'center', marginTop: 8 },
  error: { color: '#cf222e', textAlign: 'center' },
  fieldError: { color: '#cf222e', fontSize: 13 },
});
