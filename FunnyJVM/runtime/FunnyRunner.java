import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.util.Arrays;

/** Invoke a compiled Funny method. Arguments are validated by the Python CLI. */
public final class FunnyRunner {
    public static void main(String[] args) throws ReflectiveOperationException {
        Class<?> module = Class.forName(args[0]);
        Class<?>[] types = new Class<?>[args.length - 2];
        Object[] values = new Object[types.length];
        for (int i = 0; i < values.length; i++) {
            String arg = args[i + 2];
            if (arg.startsWith("[")) {
                String body = arg.substring(1, arg.length() - 1);
                int[] elements = body.isEmpty() ? new int[0]
                    : Arrays.stream(body.split(",")).mapToInt(Integer::parseInt).toArray();
                types[i] = ImmutableIntArray.class;
                values[i] = ImmutableIntArray.copyOf(elements);
            } else {
                types[i] = int.class;
                values[i] = Integer.valueOf(arg);
            }
        }
        Method method = module.getDeclaredMethod(args[1], types);
        try {
            Object result = method.invoke(null, values);
            if (result instanceof int[]) {
                System.out.println(Arrays.toString((int[]) result));
            } else if (result instanceof Object[]) {
                System.out.println(Arrays.toString((Object[]) result));
            } else {
                System.out.println(result);
            }
        } catch (InvocationTargetException failure) {
            Throwable cause = failure.getCause();
            System.err.println("JVM error in " + args[0] + "." + args[1] + " - " + cause);
            System.exit(2);
        }
    }
}
