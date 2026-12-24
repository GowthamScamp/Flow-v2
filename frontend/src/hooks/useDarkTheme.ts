import { useTheme } from "../store/theme";
import { useMediaQuery } from "./useMediaQuery";

/** Whether the page is dark now, for what is not coloured by the stylesheet. */
export function useDarkTheme(): boolean {
  const theme = useTheme((state) => state.theme);
  const systemDark = useMediaQuery("(prefers-color-scheme: dark)");
  return theme === "dark" || (theme === "system" && systemDark);
}
