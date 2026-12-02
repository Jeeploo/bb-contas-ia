type UsuarioOperacional = { permissoes: readonly string[] };

export const perfilChecker = (usuario?: UsuarioOperacional) => usuario?.permissoes.includes("checker") ?? false;
export const perfilMaker = (usuario?: UsuarioOperacional) => usuario?.permissoes.includes("maker") ?? false;

const avataresDemo: Readonly<Record<string, string>> = {
  "DEMO-apresentador": "/assets/avatar-demo.png",
  "DEMO-barbara": "/assets/avatar-demo-feminino.jpeg",
  "DEMO-camila": "/assets/avatar-demo-feminino.jpeg",
  "DEMO-fernanda": "/assets/avatar-demo-feminino.jpeg",
  "DEMO-luiz": "/assets/avatar-demo.png",
  "DEMO-marcos": "/assets/avatar-demo.png",
  "DEMO-pedro": "/assets/avatar-demo.png",
  "DEMO-rafael": "/assets/avatar-demo.png",
};

export function avatarUsuario(usuario?: { matricula: string; avatar_url?: string | null }) {
  return usuario?.avatar_url || (usuario && avataresDemo[usuario.matricula]) || "/assets/avatar-demo.png";
}
