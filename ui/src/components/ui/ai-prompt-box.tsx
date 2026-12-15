import React from "react";
import { ArrowUp, ChevronUp, Square } from "lucide-react";
import { cn } from "@/lib/utils";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";

interface TextareaProps extends React.TextareaHTMLAttributes<HTMLTextAreaElement> {
  className?: string;
}
const Textarea = React.forwardRef<HTMLTextAreaElement, TextareaProps>(({ className, ...props }, ref) => (
  <textarea
    className={cn(
      "flex w-full rounded-md border-none bg-transparent px-3 py-2.5 text-base text-foreground placeholder:text-gray-400 focus-visible:outline-none focus-visible:ring-0 disabled:cursor-not-allowed disabled:opacity-50 min-h-[44px] max-lg:min-h-9 max-lg:py-1.5 max-lg:text-sm resize-none scrollbar-thin scrollbar-thumb-border scrollbar-track-transparent",
      className
    )}
    ref={ref}
    rows={1}
    {...props}
  />
));
Textarea.displayName = "Textarea";

interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: "default" | "outline" | "ghost";
  size?: "default" | "sm" | "lg" | "icon";
}
const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant = "default", size = "default", ...props }, ref) => {
    const variantClasses = {
      default: "bg-primary text-primary-foreground hover:bg-primary/80",
      outline: "border bg-transparent hover:bg-accent",
      ghost: "bg-transparent hover:bg-accent",
    };
    const sizeClasses = {
      default: "h-10 px-4 py-2",
      sm: "h-8 px-3 text-sm",
      lg: "h-12 px-6",
      icon: "h-8 w-8 rounded-full aspect-[1/1]",
    };
    return (
      <button
        className={cn(
          "inline-flex items-center justify-center font-medium transition-all duration-200 motion-safe:enabled:hover:scale-105 focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50",
          variantClasses[variant],
          sizeClasses[size],
          className
        )}
        ref={ref}
        {...props}
      />
    );
  }
);
Button.displayName = "Button";

interface PromptInputContextType {
  isLoading: boolean;
  value: string;
  setValue: (value: string) => void;
  maxHeight: number | string;
  onSubmit?: () => void;
  disabled?: boolean;
}
const PromptInputContext = React.createContext<PromptInputContextType>({
  isLoading: false,
  value: "",
  setValue: () => {},
  maxHeight: 240,
  onSubmit: undefined,
  disabled: false,
});
function usePromptInput() {
  const context = React.useContext(PromptInputContext);
  if (!context) throw new Error("usePromptInput must be used within a PromptInput");
  return context;
}

interface PromptInputProps {
  isLoading?: boolean;
  value?: string;
  onValueChange?: (value: string) => void;
  maxHeight?: number | string;
  onSubmit?: () => void;
  children: React.ReactNode;
  className?: string;
  disabled?: boolean;
}
const PromptInput = React.forwardRef<HTMLDivElement, PromptInputProps>(
  (
    { className, isLoading = false, maxHeight = 240, value, onValueChange, onSubmit, children, disabled = false },
    ref
  ) => {
    const [internalValue, setInternalValue] = React.useState(value || "");
    const handleChange = (newValue: string) => {
      setInternalValue(newValue);
      onValueChange?.(newValue);
    };
    return (
        <PromptInputContext.Provider
          value={{
            isLoading,
            value: value ?? internalValue,
            setValue: onValueChange ?? handleChange,
            maxHeight,
            onSubmit,
            disabled,
          }}
        >
          <div
            ref={ref}
            className={cn(
              "rounded-3xl max-lg:rounded-2xl border bg-white dark:border-[#444444] dark:bg-[#1F2023] p-2 max-lg:p-1.5 shadow-[0_8px_30px_rgba(0,0,0,0.12)] dark:shadow-[0_8px_30px_rgba(0,0,0,0.24)] transition-all duration-300",
              className
            )}
          >
            {children}
          </div>
        </PromptInputContext.Provider>
    );
  }
);
PromptInput.displayName = "PromptInput";

interface PromptInputTextareaProps {
  disableAutosize?: boolean;
  placeholder?: string;
}
const PromptInputTextarea: React.FC<PromptInputTextareaProps & React.ComponentProps<typeof Textarea>> = ({
  className,
  onKeyDown,
  disableAutosize = false,
  placeholder,
  ...props
}) => {
  const { value, setValue, maxHeight, onSubmit, disabled } = usePromptInput();
  const textareaRef = React.useRef<HTMLTextAreaElement>(null);

  React.useEffect(() => {
    if (disableAutosize || !textareaRef.current) return;
    textareaRef.current.style.height = "auto";
    textareaRef.current.style.height =
      typeof maxHeight === "number"
        ? `${Math.min(textareaRef.current.scrollHeight, maxHeight)}px`
        : `min(${textareaRef.current.scrollHeight}px, ${maxHeight})`;
  }, [value, maxHeight, disableAutosize]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      onSubmit?.();
    }
    onKeyDown?.(e);
  };

  return (
    <Textarea
      ref={textareaRef}
      value={value}
      onChange={(e) => setValue(e.target.value)}
      onKeyDown={handleKeyDown}
      className={cn("text-base max-lg:text-sm", className)}
      disabled={disabled}
      placeholder={placeholder}
      {...props}
    />
  );
};

interface PromptInputActionsProps extends React.HTMLAttributes<HTMLDivElement> {}
const PromptInputActions: React.FC<PromptInputActionsProps> = ({ children, className, ...props }) => (
  <div className={cn("flex items-center gap-2", className)} {...props}>
    {children}
  </div>
);

const darkDropdownContentClass =
  "z-50 min-w-[8rem] rounded-xl border bg-popover p-1 text-popover-foreground shadow-lg dark:border-[#333333] dark:bg-[#1F2023]";
const darkDropdownItemClass =
  "relative flex w-full cursor-default items-center gap-2 rounded-md px-2 py-1.5 text-xs outline-none transition-colors focus:bg-accent focus:text-accent-foreground dark:focus:bg-[#3A3A40] data-[disabled]:pointer-events-none data-[disabled]:opacity-50";

export interface PromptInputModelOption {
  label: string;
  value: string;
}

interface PromptInputBoxProps {
  onSend: (message: string) => void;
  isLoading?: boolean;
  /** Stops what is loading: the send button turns into a stop button. */
  onStop?: () => void;
  placeholder?: string;
  className?: string;
  models: readonly PromptInputModelOption[];
  model: string;
  onModelChange: (value: string) => void;
  /** Buttons on the left of the toolbar. */
  tools?: React.ReactNode;
}
export const PromptInputBox = ({
  onSend,
  isLoading = false,
  onStop,
  placeholder = "Type your message here...",
  className,
  models,
  model,
  onModelChange,
  tools,
}: PromptInputBoxProps) => {
  const [input, setInput] = React.useState("");
  const selectedModel = models.find((m) => m.value === model) ?? models[0];
  const canSend = input.trim() !== "" && !isLoading;

  const handleSubmit = () => {
    if (!canSend) return;
    onSend(input.trim());
    setInput("");
  };

  return (
    <PromptInput
      value={input}
      onValueChange={setInput}
      isLoading={isLoading}
      onSubmit={handleSubmit}
      className={cn("w-full", className)}
      disabled={isLoading}
    >
      <PromptInputTextarea placeholder={placeholder} />

      <PromptInputActions className="flex items-center justify-end gap-1.5 p-0 pt-2 max-lg:pt-1">
        <div className="mr-auto flex items-center gap-1">{tools}</div>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <button
              type="button"
              className="flex items-center gap-1 rounded-full bg-muted px-3 py-1 text-[11px] font-medium text-foreground transition-all duration-200 motion-safe:enabled:hover:scale-105 hover:bg-accent dark:bg-[#2E3033] dark:hover:bg-[#3A3A40]"
            >
              {selectedModel?.label ?? model}
              <ChevronUp className="h-3 w-3" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent side="top" align="end" className={darkDropdownContentClass}>
            {models.map((m) => (
              <DropdownMenuItem key={m.value} onClick={() => onModelChange(m.value)} className={darkDropdownItemClass}>
                <span className={cn("size-1 shrink-0 rounded-full", m.value === model ? "bg-foreground" : "bg-transparent")} />
                {m.label}
              </DropdownMenuItem>
            ))}
          </DropdownMenuContent>
        </DropdownMenu>

        <Button
          size="icon"
          aria-label={isLoading ? 'Stop' : 'Send message'}
          className="h-8 w-8 max-lg:h-7 max-lg:w-7 rounded-full bg-(--brand) text-white hover:bg-[color-mix(in_oklab,var(--brand)_80%,black)]"
          onClick={isLoading ? onStop : handleSubmit}
          disabled={isLoading ? !onStop : !canSend}
        >
          {isLoading ? <Square className="h-3.5 w-3.5 fill-current" /> : <ArrowUp className="h-4 w-4" />}
        </Button>
      </PromptInputActions>
    </PromptInput>
  );
};
