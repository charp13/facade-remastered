package java.lang;

public final class StringBuilder implements CharSequence {
  private StringBuffer b;

  public StringBuilder() { b = new StringBuffer(); }
  public StringBuilder(int capacity) { b = new StringBuffer(capacity); }
  public StringBuilder(String s) { b = new StringBuffer(s); }
  public StringBuilder(CharSequence s) { b = new StringBuffer(s == null ? "null" : s.toString()); }

  public StringBuilder append(Object o) { b.append(o); return this; }
  public StringBuilder append(String s) { b.append(s); return this; }
  public StringBuilder append(StringBuffer s) { b.append(s); return this; }
  public StringBuilder append(CharSequence s) { b.append(s == null ? "null" : s.toString()); return this; }
  public StringBuilder append(CharSequence s, int start, int end) { String x = s == null ? "null" : s.toString(); b.append(x.substring(start, end)); return this; }
  public StringBuilder append(char[] s) { b.append(s); return this; }
  public StringBuilder append(char[] s, int start, int end) { b.append(s, start, end); return this; }
  public StringBuilder append(boolean v) { b.append(v); return this; }
  public StringBuilder append(char v) { b.append(v); return this; }
  public StringBuilder append(int v) { b.append(v); return this; }
  public StringBuilder append(long v) { b.append(v); return this; }
  public StringBuilder append(float v) { b.append(v); return this; }
  public StringBuilder append(double v) { b.append(v); return this; }

  public int length() { return b.length(); }
  public char charAt(int i) { return b.charAt(i); }
  public CharSequence subSequence(int s, int e) { return b.subSequence(s, e); }
  public String toString() { return b.toString(); }

  public void setCharAt(int i, char c) { b.setCharAt(i, c); }
  public StringBuilder reverse() { b.reverse(); return this; }
  public StringBuilder delete(int s, int e) { b.delete(s, e); return this; }
  public StringBuilder deleteCharAt(int i) { b.deleteCharAt(i); return this; }
  public StringBuilder insert(int o, Object x) { b.insert(o, x); return this; }
  public StringBuilder insert(int o, String x) { b.insert(o, x); return this; }
  public StringBuilder insert(int o, char x) { b.insert(o, x); return this; }
  public StringBuilder insert(int o, int x) { b.insert(o, x); return this; }
  public StringBuilder insert(int o, long x) { b.insert(o, x); return this; }
  public StringBuilder insert(int o, float x) { b.insert(o, x); return this; }
  public StringBuilder insert(int o, double x) { b.insert(o, x); return this; }
  public StringBuilder insert(int o, boolean x) { b.insert(o, x); return this; }
  public StringBuilder replace(int s, int e, String str) { b.replace(s, e, str); return this; }
  public String substring(int s) { return b.substring(s); }
  public String substring(int s, int e) { return b.substring(s, e); }
  public int indexOf(String s) { return b.indexOf(s); }
  public int lastIndexOf(String s) { return b.lastIndexOf(s); }
  public void setLength(int n) { b.setLength(n); }
  public int capacity() { return b.capacity(); }
  public void ensureCapacity(int n) { b.ensureCapacity(n); }
  public void getChars(int s, int e, char[] d, int dstart) { b.getChars(s, e, d, dstart); }
}


