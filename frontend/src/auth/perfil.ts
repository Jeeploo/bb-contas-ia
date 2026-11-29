export const perfilChecker = (funcao?: string) => /(?:^|\s)checker(?:$|\s)/i.test(funcao ?? "") || funcao?.toLowerCase() === "limite-baixo";
