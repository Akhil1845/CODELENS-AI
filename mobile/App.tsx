import React, { useEffect, useState } from "react";
import { SafeAreaView, ScrollView, StyleSheet, Text, TextInput, TouchableOpacity, View } from "react-native";
import { CodeLensMobileClient, type MobileProjectSummary } from "./src/api/client";

const DEFAULT_API = "http://127.0.0.1:8000";

export default function App() {
  const [apiUrl, setApiUrl] = useState(DEFAULT_API);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [projects, setProjects] = useState<MobileProjectSummary[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!token) return;
    const client = new CodeLensMobileClient(apiUrl, token);
    client
      .listProjects()
      .then(setProjects)
      .catch((err) => setError(err instanceof Error ? err.message : String(err)));
  }, [apiUrl, token]);

  const handleSignIn = async () => {
    setError(null);
    try {
      const client = new CodeLensMobileClient(apiUrl);
      const tok = await client.login(email.trim(), password);
      setToken(tok);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <SafeAreaView style={styles.container}>
      <ScrollView contentContainerStyle={styles.content}>
        <Text style={styles.title}>CodeLens AI Mobile</Text>
        {!token ? (
          <View style={styles.card}>
            <TextInput style={styles.input} value={apiUrl} onChangeText={setApiUrl} placeholder="API URL" />
            <TextInput style={styles.input} value={email} onChangeText={setEmail} placeholder="Email" autoCapitalize="none" />
            <TextInput style={styles.input} value={password} onChangeText={setPassword} placeholder="Password" secureTextEntry />
            <TouchableOpacity style={styles.button} onPress={() => void handleSignIn()}>
              <Text style={styles.buttonText}>Sign In</Text>
            </TouchableOpacity>
            {error && <Text style={styles.error}>{error}</Text>}
          </View>
        ) : (
          <View style={styles.card}>
            <Text style={styles.subtitle}>Projects ({projects.length})</Text>
            {projects.map((p) => (
              <View key={p.id} style={styles.row}>
                <Text style={styles.rowTitle}>{p.name}</Text>
                <Text style={styles.rowMeta}>{p.source_type} · {p.status}</Text>
              </View>
            ))}
          </View>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: "#0f172a" },
  content: { padding: 20, gap: 16 },
  title: { fontSize: 22, fontWeight: "700", color: "#f8fafc" },
  subtitle: { fontSize: 16, fontWeight: "600", color: "#e2e8f0" },
  card: { backgroundColor: "#1e293b", borderRadius: 12, padding: 16, gap: 10 },
  input: { backgroundColor: "#0f172a", color: "#f8fafc", padding: 10, borderRadius: 8 },
  button: { backgroundColor: "#0284c7", padding: 12, borderRadius: 8, alignItems: "center" },
  buttonText: { color: "#ffffff", fontWeight: "600" },
  error: { color: "#fb7185", fontSize: 13 },
  row: { borderTopWidth: 1, borderTopColor: "#334155", paddingTop: 8 },
  rowTitle: { color: "#f8fafc", fontWeight: "600" },
  rowMeta: { color: "#94a3b8", fontSize: 12 },
});
